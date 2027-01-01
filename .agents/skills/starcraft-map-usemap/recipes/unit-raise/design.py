"""설계 파일의 칸과 글. 칸의 표 하나로 형식 검사, 기본값, --form, NOTES 의 표가 모두 나온다.

줄마다: 자리 | 이름 | 꼴 | 꼭(*) 이나 기본값(=값) | 뜻. 기본값이 들어간 칸은 만들 때 알려 준다.
꼴: 수, 정수, 글, 자리([x, y] 타일), 무리({이름: 수}), 목록, 표.
"""
import copy
import json
import os
import re

from common import RecipeError

TABLE = """
|concept|글|*|어떤 상황인지 한 문장
|dilemmas|목록|*|플레이어가 계속 하는 고민 2~4가지
|players|정수|=0|사람 수. 비우거나 0 이면 앉을 수 있는 만큼 모두: 7명에서 함정 건물이 있으면 하나, 적 기지마다 하나를 뺀다
|few|글|=null|사람 수를 최대보다 적게 하는 까닭. 사용자가 바랐거나 컨셉에 꼭 필요할 때만
|scale|정수|=1|인원 보정. 1 이면 설계에 적은 적의 수가 혼자일 때이고, 게임에 남아 있는 사람이 많을수록 나오는 수가 는다. 바뀌는 것은 수뿐이다. 0 이면 끈다: 몇 명이 하든 가득 찼을 때의 수가 나온다
|grow|수|=0.5|한 사람이 늘 때마다 보내는 적, 쏟아지는 적, 매복, 습격, 보스의 부하가 혼자일 때의 몇 배씩 더 나오나
|grow_laid|수|=0.25|한 사람이 늘 때마다 처음부터 깔린 떼가 혼자일 때의 몇 배씩 더 깔리나
|size|자리|*|[가로, 세로] 타일. 64·96·128·192·256
|difficulty|표|*|난이도와 길이
|bend|표|={}|검사를 푸는 까닭(사용자가 한 말). 지금 풀 수 있는 것은 same(예시와 닮기) 하나다. 취향은 거절하지 않고 알려 주기만 한다
|start|표|*|무엇으로 시작하나
|recruit|표|*|유닛을 늘리는 방법. train, draw, merge 를 하나 넘게. 섞어도 된다
|build|표|=null|일꾼(SCV, 프로브, 드론)을 뽑아 건물을 직접 짓기
|heroes|목록|=[]|영웅을 얻는 방법들. 비우면 영웅이 없다
|hero_limit|정수|=0|한 사람이 가질 수 있는 영웅 수. 0 이면 제한 없음
|supply|정수|=24|뽑을 수 있는 인구. 뽑기권과 합치기로 나온 유닛에는 걸리지 않는다
|upgrade|표|*|공·방업
|exchange|목록|*|[[점수, 미네랄], …] 작은 점수부터
|heal|표|*|회복
|units|표|*|우리 유닛과 영웅 {이름표: 값}
|foes|표|*|적 {이름표: 값}
|land|표|*|땅
|rooms|목록|*|방과 길. 첫 방은 home
|home|표|*|시작 구역의 자리
|base|표|*|건물이 있는 구역. 시작 구역과 벽으로 떨어뜨린다
|desk|표|=null|난이도를 고르거나 돈을 보내는 따로 떨어진 작은 구역
|sites|목록|*|부술 건물들. 모의는 적은 차례로 민다
|traps|목록|=[]|밟으면 적이 나오는 자리
|raids|목록|=[]|정한 때 본진에 나타나는 무리
|warps|목록|=[]|지름길
|feats|목록|=[]|몇 마리 잡으면 저마다 받는 것
|jump|표|=null|돈을 내는 위험한 순간이동. 시작 구역의 그 사람 앞에 서면 한 명이 정한 곳들 가운데 아무 데로나 떨어진다
|towns|목록|=[]|살아 있는 적 기지. 컴퓨터가 일꾼과 생산 건물을 가지고 스스로 짓고 뽑고 쳐들어온다. 모의는 이것을 못 잰다
|end|표|*|끝맺음
|options|표|={}|선택 항목. levels, gift
|staff|표|={}|서 있는 사람, 심부름꾼, 뽑기권으로 쓸 유닛. 안 적은 자리는 알아서 고른다
|names|표|*|서 있는 사람과 장식 건물의 이름
|texts|표|*|글
difficulty|level|글|*|쉬움, 보통, 어려움, 아주 어려움
difficulty|minutes|자리|*|[짧게, 길게] 한 판의 분. 모의가 이 안인지 본다
start|how|글|*|given 정해 주기, pick 골라서, draw 뽑기권으로
start|ore|수|*|시작 미네랄
start|give|무리|=null|given: {유닛: 수}
start|picks|목록|=null|pick: [{"unit", "count"}] 고를 유닛
start|hall|표|=null|pick: 고르는 방 {"at", "r", "high"}. 견본 유닛이 한 줄로 서고, 심부름꾼을 앞에 세우면 고른 것이다
start|tickets|정수|=0|draw: 뽑기권 수
start|rare|정수|=0|draw: 고급 뽑기권 수
start|revive|정수|=0|모두 잃고 돈도 없을 때 다시 일으켜 주는 횟수. 시작할 때처럼 다시 받거나, 고르거나, 뽑기권 한 장을 받는다
recruit|train|표|=null|건물에서 뽑기
recruit|draw|표|=null|뽑기권이나 돈으로 랜덤 뽑기
recruit|merge|표|=null|유닛을 합치기
recruit|unique|정수|=3|이 별부터는 고급 뽑기권과 별 합계가 큰 합치기에서 팀에 하나뿐이다. 누가 가지고 있으면 다시 굴린다. 0 이면 끈다
recruit|unique_sum|정수|=0|별 합계가 얼마부터 하나뿐인 것을 따지나. 0 이면 가장 높은 별 둘의 합계보다 하나 작은 것부터
recruit.train|units|목록|*|건물에서 뽑는 유닛의 이름표들. 필요한 건물은 저절로 놓인다
build|worker|표|*|일꾼 {"unit", "name", "hp", "price", "seconds"}. 뽑는 건물이 저절로 놓이고, 뽑으면 시작 구역으로 나온다
build|floor|글|*|고쳐 주는 사람과 환전해 주는 사람 둘레에만 까는, 걷지만 못 짓는 바닥. Badlands 는 Rocky Ground. 회복하면서 벙커로 거저 버티지 못하게 한다
build|list|목록|*|지을 수 있는 건물들. 그 일꾼이 짓는 것이면 된다. 요구 건물은 저절로 놓인다. 프로토스는 파일런, 저그는 해처리도 함께 적는다
build.worker|unit|글|="Terran SCV"|Terran SCV, Protoss Probe, Zerg Drone. 드론은 지으면서 사라진다
build.worker|name|글|*|이름
build.worker|hp|수|*|체력
build.worker|price|수|*|값
build.worker|seconds|수|=1|뽑는 초
build.list[]|unit|글|*|건물의 영문 이름. 성큰과 스포어는 크립 콜로니도 함께 적는다
build.list[]|name|글|*|이름
build.list[]|hp|수|*|체력
build.list[]|shield|수|=0|보호막
build.list[]|price|수|*|값
build.list[]|seconds|수|=10|짓는 초
build.list[]|hit|수|=null|쏘는 건물의 한 방 피해. 비우면 게임 기본값
recruit.draw|at|자리|*|뽑아 주는 사람 자리
recruit.draw|price|수|*|한 번 값. 0 이면 돈으로는 못 뽑고 뽑기권으로만
recruit.draw|pool|무리|*|{유닛 이름표나 ticket, rare, none: 몫}. 뒤에 *2 를 붙이면 둘. none 은 빈손 꽝이고 원본에는 없다
recruit.draw|rare|무리|=null|고급 뽑기권에서 나오는 것. 적는 법은 pool 과 같다
recruit.merge|at|자리|*|합쳐 주는 사람 자리
recruit.merge|price|수|=0|한 번 합칠 때 드는 돈
recruit.merge|sums|표|=null|{별 합계: {나오는 것: 몫}}. 별이 달라도 아무나 하나씩 넣으면 별이 쌓이고, 둘이 되면 그 합계로 결과가 나온다. 낮은 유닛도 섞어 적는다
recruit.merge|rules|목록|=[]|정한 것끼리만 합치기. [{"of": {유닛: 수} 이나 "stars": 같은 별 과 "count": 수, "give": {나오는 것: 몫}}]
heroes[]|unit|글|*|영웅의 이름표
heroes[]|by|글|*|ore 돈으로, goal 건물을 다 부수면 공짜로
heroes[]|from|글|*|바칠 유닛의 이름표. 영웅에서 더 센 영웅으로도 된다
heroes[]|price|수|=0|ore: 미네랄
heroes[]|after|목록|=[]|goal: 다 부숴야 하는 sites 의 id
upgrade|first|수|*|공업 첫 단계 값
upgrade|step|수|*|단계마다 오르는 값
upgrade|start|정수|=0|시작 단계
upgrade|max|정수|=255|끝 단계. 공격, 방어, 보호막 모두
upgrade|cap|글|=null|0에서 시작해 255까지 가지 않는 까닭. 사용자가 바랐거나(그 말을 그대로) 낮게 막아야 놀이가 될 때만. 요구 건물이 필요하다거나 원본이 그랬다는 것은 까닭이 아니다
upgrade|seconds|수|=0|업그레이드와 기술 연구에 걸리는 초. 0 이면 누르자마자 끝난다
upgrade|why|글|=null|연구가 1초 넘게 걸려야 하는 까닭. 기다리는 것이 이 맵의 컨셉일 때만 적는다
upgrade|armor|자리|=null|[첫 단계 값, 오르는 값] 방업만 다르게 할 때
upgrade|extra|수|=200|사거리 업, 스팀팩 같은 한 번짜리 연구 값
heal|home|정수|*|1 이면 시작 구역의 고쳐 주는 사람 옆에서 바로 다 낫는다. 0 이면 안 낫는다(트리거로는 조금씩 채울 수 없다)
heal|healer|표|=null|건물에서 뽑으면 바로 사라지면서 어디에 있든 내 부대가 낫는 유닛 {"unit", "name", "price", "seconds"}
heal|field|표|=null|밖에 서서 점수를 받고 고쳐 주는 사람 {"score", "at": [[x, y], …]}
heal.healer|unit|글|*|영문 유닛 이름. 뽑는 건물이 이미 있어야 한다
heal.healer|name|글|*|이름
heal.healer|price|수|*|값
heal.healer|seconds|수|*|뽑는 초
heal.field|score|수|*|한 번 받는 점수
heal.field|at|목록|*|자리들
units{}|unit|글|*|영문 유닛 이름
units{}|name|글|*|맵에 보이는 이름
units{}|hp|수|*|체력
units{}|shield|수|=0|보호막
units{}|armor|수|=0|시작 방어
units{}|hit|수|*|0단계의 한 방 피해
units{}|bonus|수|*|공업 한 단계에 느는 피해
units{}|price|수|=null|건물에서 뽑는 값
units{}|seconds|수|=10|뽑는 초
units{}|stars|정수|=0|합치기의 별. 뽑혔을 때 글에도 쓴다
units{}|note|글|=null|뽑혔을 때 나오는 한 줄
units{}|skill|표|=null|저절로 도는 능력. 시작 구역 안에서는 쉰다. 아래 type 마다 쓰는 칸이 다르다
units{}.skill|type|글|*|strike 안 죽는 도우미가 잠깐 나와 둘레를 때린다, mine 함정을 깔고 cap 만큼 모이면 적 발밑으로 옮긴다, grow 병사가 모이면 더 센 병사로 바뀐다, erase 둘레의 정한 적을 지운다, greed 환전할 때 더 받는다, summon 병사를 부른다, heal 둘레 회복, shield 보호막, energy 마나
units{}.skill|every|수|=0|몇 초마다. erase 와 greed 에는 없다
units{}.skill|unit|글|=null|strike, mine, summon: 나오는 유닛의 영문 이름
units{}.skill|name|글|=null|그 유닛의 이름
units{}.skill|count|정수|=1|한 번에 나오는 수
units{}.skill|cap|정수|=5|summon, mine: 이만큼까지. grow: 마지막 병사가 이만큼이면 쉰다
units{}.skill|burst|정수|=3|mine: 적 발밑에 다시 까는 수
units{}.skill|hit|수|=null|나오는 유닛의 한 방 피해. 비우면 게임 기본값
units{}.skill|hp|수|=null|나오는 유닛의 체력. 비우면 게임 기본값
units{}.skill|chain|목록|=null|grow: 약한 병사부터 [{"unit", "name", "hp", "hit"}, …]
units{}.skill|need|정수|=5|grow: 이만큼 모이면 다음 병사 하나로 바뀐다
units{}.skill|foes|목록|=null|erase: 지우는 적의 이름표들
units{}.skill|percent|수|=150|greed: 환전 %
foes{}|unit|글|*|영문 유닛 이름. 적마다 다른 유닛
foes{}|name|글|*|이름
foes{}|hp|수|*|체력
foes{}|shield|수|=0|보호막
foes{}|armor|수|*|방어
foes{}|hit|수|*|한 방 피해(무기에 적히는 값)
land|tileset|글|*|타일셋 이름
land|style|글|*|isom 절벽과 언덕, rect 반듯한 방
land|wall|글|*|벽이 되는 지형. rect 는 못 걷는 지형이나 "없음"
land|floor|글|*|길과 방의 바닥
land|seed|정수|=1|물결과 얼룩을 바꾸는 번호
land|doodads|정수|=60|바위와 풀 수
land|blots|목록|=[]|[[지형, 드문 정도 -1~1, 벼랑에서 떨어진 칸, 언덕이면 1], …] 바닥 얼룩
land|paint|목록|=[]|[[지형, 모양], …] 정한 자리에 칠한다
land|trim|글|=null|rect: 방 가장자리에 두 칸 두르는 바닥
land|reveal|목록|=[]|처음부터 보이게 할 자리들. 시작 구역은 늘 보인다
rooms[]|id|글|*|방 이름
rooms[]|at|자리|=null|가운데. r 과 함께
rooms[]|r|자리|=null|[가로, 세로] 반지름
rooms[]|corner|수|=2.6|모서리. 2 는 타원, 클수록 네모
rooms[]|points|목록|=null|at·r 대신 꼭짓점
rooms[]|from|글|=null|이을 앞 방. 갈래는 같은 방을 여럿이 적는다
rooms[]|via|목록|=[]|길이 지나갈 자리
rooms[]|width|수|=8|길 폭
rooms[]|high|정수|=0|1 이면 언덕 위. 벽이 되는 높은 땅을 그대로 쓴다
rooms[]|ramp|표|=null|언덕과 앞 방을 잇는 램프 {"at", "down": left·right}
rooms[]|floor|글|=null|방 바닥 지형
rooms[]|lock|목록|=[]|이 건물들을 다 부숴야 들어간다
rooms[]|laid|목록|=[]|처음부터 깔려 있는 떼 [{"foes": 무리, "groups": 몇 무리}]. 자리는 고르게 저절로 정한다
rooms[]|guards|무리|=null|벼랑에 붙어 서 있는 적과 수. 성큰, 캐논 따위
rooms[]|clutter|정수|=0|못 지나가게 깔린 적 건물 수. 종류는 names.clutter
home|start|자리|*|유닛이 나오는 자리
home|heal|자리|*|고쳐 주는 사람 자리
home|exchange|자리|*|환전해 주는 사람 자리
home|hero|자리|=null|돈으로 영웅을 만드는 사람 자리. heroes 에 ore 가 있으면 적는다
base|at|자리|*|가운데
base|r|자리|*|[가로, 세로] 반지름
base|corner|수|=14|모서리
base|high|정수|=0|1 이면 언덕 위
desk|at|자리|*|가운데
desk|r|자리|*|[가로, 세로] 반지름
desk|corner|수|=14|모서리
desk|high|정수|=0|1 이면 언덕 위
sites[]|id|글|*|이름표
sites[]|room|글|*|있는 방
sites[]|unit|글|*|영문 건물 이름. 값이 다르면 종류도 달라야 한다
sites[]|name|글|*|이름
sites[]|at|자리|*|자리. 놓을 수 있는 가까운 곳으로 조금 옮겨진다
sites[]|hp|수|*|체력
sites[]|armor|수|*|방어
sites[]|reward|표|=null|부수면 모두가 받는 것 {"score", "ore", "tickets", "rare", "units": 무리}
sites[]|pay|글|=broken|broken 부수자마자, cleared 쏟아진 적을 다 잡은 뒤(함정 건물)
sites[]|need|정수|=1|0 이면 안 부숴도 되는 건물
sites[]|spawn|목록|=[]|적을 내보내는 방식들. 여럿 섞어도 된다
sites[]|burst|목록|=[]|부수면 차례로 쏟아지는 무리들. 한 명 몫
sites[]|gap|수|=9|쏟아지는 무리 사이 초
sites[].spawn[]|how|글|*|march 본진으로 쳐들어온다, inside 우리가 방에 있을 때만 나온다
sites[].spawn[]|foes|무리|*|한 번에 나오는 무리. 한 명 몫
sites[].spawn[]|every|수|*|몇 초마다
sites[].spawn[]|after|글|=null|이 건물이 부서져야 시작
sites[].spawn[]|first|수|=6|시작하고 몇 초 뒤부터
sites[].spawn[]|limit|정수|=24|inside: 그 방에 이만큼 있으면 쉰다
traps[]|at|자리|*|자리
traps[]|size|수|=3|한 변(타일)
traps[]|foes|무리|*|나오는 무리. 한 명 몫
raids[]|seconds|수|*|시작하고 몇 초 뒤
raids[]|at|자리|*|나타나는 자리
raids[]|foes|무리|*|한 명 몫
raids[]|say|글|=null|미리 알리는 글
warps[]|at|자리|*|들어가는 자리
warps[]|to|자리|*|나오는 자리
warps[]|name|글|*|이름
warps[]|after|글|=null|이 건물을 부수면 열린다
feats[]|foe|글|*|적의 이름표
feats[]|kills|정수|*|잡은 수
feats[]|reward|표|*|받는 것 {"score", "ore", "tickets", "rare", "units"}
jump|at|자리|*|보내 주는 사람 자리
jump|price|수|*|한 명 보내는 값
jump|to|목록|*|[{"name", "at"}] 떨어지는 곳 둘 넘게. 적이 많은 데로 잡는다
towns[]|name|글|*|이름
towns[]|race|글|*|terran, protoss, zerg. 그 종족의 AI 가 돈다
towns[]|at|자리|*|본진 건물 자리. 둘레 12타일은 비워 둔다
towns[]|workers|정수|=8|일꾼 수
towns[]|minerals|정수|=8|미네랄 덩이 수
towns[]|buildings|무리|*|처음부터 있는 생산 건물 {영문 이름: 수}
towns[]|hp|수|=1|컴퓨터가 뽑는 유닛의 체력은 게임 기본값의 몇 배. foes 에 적은 유닛은 적은 값 그대로다
towns[]|hit|수|=1|피해도 마찬가지
towns[]|script|글|=null|AI 스크립트. 비우면 그 종족의 캠페인 Insane
towns[]|again|정수|=1|1 이면 스크립트를 계속 다시 부른다(원본 방식), 0 이면 한 번만
end|win|글|*|boss 보스를 잡으면, sites 건물을 다 부수면, wipe 적이 하나도 없으면
end|sites|목록|=[]|sites: 부숴야 하는 건물들. 비우면 need 가 1 인 것 모두
end|boss|표|=null|boss: {"foe", "at", "count", "after": 건물 id, "spawn": {foes, every}}
end.boss|foe|글|*|보스의 이름표
end.boss|at|자리|*|나오는 자리
end.boss|count|정수|=1|몇 기. 사람 수와 상관없다
end.boss|after|글|*|이 건물을 부수면 나온다
end.boss|spawn|표|=null|살아 있는 동안 {"foes", "every"}
options|levels|표|=null|시작할 때 난이도 고르기. desk 가 있어야 한다
options|gift|표|=null|같은 편에게 돈 보내기. desk 가 있어야 한다
options.levels|rows|목록|*|[{"name", "unit", "at", "percent", "laid"}] 이름, 서 있을 유닛, 자리, 환전 %, 더 까는 떼 %
options.levels|usual|글|*|안 고르면 되는 난이도. percent 100, laid 0
options.levels|wait|수|*|기다리는 초
options.gift|amount|수|*|한 번에 보내는 미네랄
options.gift|at|목록|*|사람마다 받는 자리
staff|exchange|글|=null|환전해 주는 유닛. 비우면 Terran Ghost
staff|heal|글|=null|고쳐 주는 유닛(시작 구역과 밖). 비우면 Terran Medic
staff|hero|글|=null|돈으로 영웅을 만들어 주는 유닛. 비우면 Alexei Stukov (Ghost)
staff|draw|글|=null|뽑아 주는 유닛. 비우면 Tassadar (Templar)
staff|merge|글|=null|합쳐 주는 유닛. 비우면 Protoss High Templar
staff|jump|글|=null|순간이동해 주는 유닛. 비우면 Infested Duran
staff|runner|글|=null|심부름꾼(고르기, 난이도, 돈 보내기). 비우면 Terran Civilian
staff|ticket|글|=null|뽑기권. 비우면 Protoss Dark Archon
staff|rare|글|=null|고급 뽑기권. 비우면 Terran SCV
names|exchange|글|*|환전해 주는 사람
names|heal|글|*|고쳐 주는 사람
names|hero|글|=null|영웅 만드는 사람
names|draw|글|=null|뽑아 주는 사람
names|merge|글|=null|합쳐 주는 사람
names|ticket|글|=null|뽑기권
names|rare|글|=null|고급 뽑기권
names|jump|글|=null|순간이동시켜 주는 사람
names|runner|글|=null|심부름꾼(고르기, 난이도, 돈 보내기)
names|clutter|표|={}|못 지나가게 깔린 적 건물 {영문 이름: 이름}
"""
# 글 칸: 이름 | 언제 쓰나 | 어떤 조건일 때 꼭 적나
TEXTS = """
title|방 목록의 제목|
description|방 목록의 설명|
briefing|시작 전 화면의 글들(목록)|
objectives|임무 창|
forces|[우리 편, 적 편] 이름|
board|점수판|
start|시작하자마자|
tips|[{"seconds", "text"}] 때맞춰 한 번씩|
broken|건물을 부쉈을 때. ${site}, ${prize}|
victory|이겼을 때|
defeat|모두 졌을 때|
arrived|뽑은 유닛이 시작 구역으로 나올 때. ${unit}|train
healed|시작 구역에서 회복될 때마다|home
aided|밖에서 회복될 때마다. 드는 점수는 그 사람의 이름에 저절로 붙으니 적지 않는다|field
cured|치료 유닛을 뽑아 부대 전체가 나았을 때|healer
traded|점수를 미네랄로 바꿀 때마다. ${gain} 받은 미네랄|
picked|시작 유닛을 골랐을 때. ${unit}|pick
got|뽑거나 합쳐서 유닛이 나왔을 때. ${unit}, ${stars}, ${note}|luck
ticket|뽑기권이 나왔을 때|ticket
rare|고급 뽑기권이 나왔을 때|rare
banked|합치는 사람에게 하나를 넣었을 때. ${stars}|sums
jumped|순간이동했을 때. ${place}|jump
blank|빈손 꽝|none
hero|영웅을 만들었을 때. ${unit}|heroes
mixed|두 종류가 같이 서 있어 안 될 때|mixed
locked|막힌 길에 들어섰을 때. ${sites} 남은 건물 이름들|lock
ambush|숨은 적이 나왔을 때|traps
trap|함정 건물 방에 들어섰을 때. ${site}, ${prize}|optional
cleared|함정 건물의 적을 다 잡았을 때. ${prize}|optional
boss|보스가 나올 때. ${boss}|boss
opened|지름길이 열렸을 때. ${warp}|warps
choose|난이도를 고르라고. ${wait}|levels
chosen|난이도가 정해졌을 때. ${level}|levels
sent|돈을 보냈을 때. ${to}. 얼마인지는 심부름꾼의 이름에 붙는다|gift
revive|쓰러졌다가 다시 시작할 때|revive
feat|정한 수만큼 잡았을 때. ${foe}, ${kills}, ${prize}|feats
"""
SHAPES = {
    "수": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "정수": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "글": lambda v: isinstance(v, str) and bool(v),
    "자리": lambda v: isinstance(v, (list, tuple)) and len(v) == 2 and all(isinstance(a, (int, float)) for a in v),
    "무리": lambda v: isinstance(v, dict) and bool(v) and all(isinstance(a, (int, float)) and a > 0 for a in v.values()),
    "목록": lambda v: isinstance(v, (list, tuple)),
    "표": lambda v: isinstance(v, dict),
}
FIELDS = [line.split("|", 4) for line in TABLE.strip().split("\n")]
WORDS = [line.split("|") for line in TEXTS.strip().split("\n")]


def places(design, spot):
    """spot 에 맞는 실제 자리들 [(이름, 값)]."""
    out = [("", design)]
    for part in filter(None, spot.split(".")):
        key, step = part.rstrip("[]{}"), []
        for name, value in out:
            inner, here = value.get(key) if isinstance(value, dict) else None, f"{name}.{key}" if name else key
            if inner is None:
                continue
            if part.endswith("[]") and isinstance(inner, (list, tuple)):
                step += [(f"{here}[{i}]" + (f"({v['id']})" if isinstance(v, dict) and v.get("id") else ""), v) for i, v in enumerate(inner)]
            elif part.endswith("{}") and isinstance(inner, dict):
                step += [(f"{here}.{k}", v) for k, v in inner.items() if not k.startswith("_")]
            else:
                step.append((here, inner))
        out = step
    return out


def load(path, piece=None):
    """설계를 읽는다. 조각(piece)이 있으면 목록은 잇고, 표는 덮고, 나머지는 바꾼다."""
    def read(p):
        if not isinstance(p, str):
            return copy.deepcopy(p)
        try:
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError) as e:
            raise RecipeError(f"{p} 를 읽지 못했습니다: {e}")

    def lay(a, b):
        for k, v in b.items():
            a[k] = lay(a[k], v) if isinstance(v, dict) and isinstance(a.get(k), dict) else a[k] + v if isinstance(v, list) and isinstance(a.get(k), list) else v
        return a
    d = read(path)
    return lay(d, read(piece)) if piece else d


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
                        value[name] = json.loads(must[1:])
                    except ValueError:
                        value[name] = must[1:]
                    if value[name] not in (None, 0, [], {}) and name not in ("corner",):
                        filled.append(f"{here} = {value[name]}")
                elif not SHAPES[shape](value[name]):
                    bad.append(f"{here} 은 {shape} 꼴입니다({what}). 지금 {str(value[name])[:40]}")
            bad += [f"{here_ or '설계'}.{k} 은 모르는 칸입니다(쓸 수 있는 칸: {', '.join(rows)})" for here_ in [where] for k in value if k not in rows and not k.startswith("_")]
    for where, room in places(d, "rooms[]"):
        if isinstance(room, dict) and not room.get("points") and not (room.get("at") and room.get("r")):
            bad.append(f"{where} 에 at 과 r, 또는 points 가 있어야 합니다")
    return bad, filled


def table():
    """--form 과 NOTES 에 나오는 줄들."""
    out = [f"`{spot + '.' if spot else ''}{name}` | {shape} | {'꼭' if must == '*' else '' if must in ('=null', '=[]', '={}') else '기본 ' + must[1:]} | {what}" for spot, name, shape, must, what in FIELDS]
    return out + [f"`texts.{name}` | 글 | {'꼭' if not when else when + ' 일 때'} | {what}" for name, what, when in WORDS]


# --- 조사 ---

PARTICLES = {"를": ("을", "를"), "가": ("이", "가"), "는": ("은", "는"), "로": ("으로", "로")}


def particle(word, kind):
    """낱말 끝소리에 맞는 조사."""
    pair, last = PARTICLES[kind], re.sub(r"[^0-9A-Za-z가-힣]", "", re.sub(r"\\x[0-9a-fA-F]{2}|[\x01-\x1f]", "", word))[-1:]
    if last.isdigit():
        closed, rieul = last in "013678", last in "178"
    else:
        code = ord(last) - 0xAC00 if last else -1
        final = code % 28 if 0 <= code < 11172 else 0
        closed, rieul = bool(final), final == 8
    return pair[0] if closed and not (pair[0] == "으로" and rieul) else pair[1]


def say(text, values):
    """${이름} 과 ${이름를} 을 채운다."""
    def put(m):
        word = m[1]
        if word in values:
            return str(values[word])
        if word[:-1] in values and word[-1] in PARTICLES:
            base = str(values[word[:-1]])
            return base + particle(base, word[-1])
        raise RecipeError(f"모르는 자리표시입니다: ${{{word}}} (쓸 수 있는 것: {', '.join(values)})")
    out = re.sub(r"\$\{([^}]+)\}", put, text)
    if '"' in out:
        raise RecipeError("글에는 큰따옴표를 쓸 수 없습니다: " + out[:30])
    return out
