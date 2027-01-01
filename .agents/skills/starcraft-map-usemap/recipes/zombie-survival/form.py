#!/usr/bin/env python3
"""설계 파일의 형식. 칸마다 이름·종류·쓸 수 있는 값·뜻을 한 줄씩 적는다.

    python3 form.py > FORMAT.md        문서를 다시 쓴다 (FORMAT.md 를 손으로 고치지 않는다)

검사(quality.check_form)도 이 표를 읽는다. 그래서 문서와 검사가 어긋나지 않는다.
"""
from __future__ import annotations

MISSING = object()

# (칸, 종류, 꼭 있어야 하는가 — 0 안 적어도 됨, 1 꼭, 2 그 목록을 쓰면 꼭, 3 그 선택 항목을 켜면 꼭, 쓸 수 있는 값, 뜻)
#   []  목록의 칸마다    *  이름을 마음대로 정하는 칸    종류: 글 수 자리 목록 표
PARTS = [
    ("컨셉", [
        ("concept", "글", 1, "한 문장", "왜 흩어졌고, 무엇이 모자라고, 어디로 구조대가 오는가. 맵에는 안 나온다"),
        ("dilemmas", "목록", 1, "글 2~4개", "플레이어가 계속 하는 고민. 맵에는 안 나온다"),
        ("players", "수", 0, "안 적으면 6", "자리 수. 컴퓨터가 P7 과 P8 을 쓰니 6 이 최대이고, 안 적으면 6 이다. 줄이려면 `without.seats` 에 까닭을 적는다. `starts`, `shop.desks`, `shop.labs`, `build.unlock` 의 수와 같다"),
        ("scale.horde", "참거짓", 0, "안 적으면 켜짐", "인원 보정. 적이 나올 때마다 게임에 남아 있는 사람 수(죽은 사람도 센다)에 맞춰 **적의 수만** 는다. false 로 적으면 몇 명이 하든 자리가 다 찼을 때의 수가 나온다"),
        ("scale.by", "목록", 0, "안 적으면 [1, 1.4, 1.8, 1.95, 2.1, 2.25]", "1명부터 6명까지, 적이 혼자일 때의 몇 배로 나오나. 첫 수는 1 이고 뒤로 갈수록 커진다"),
    ]),
    ("지형", [
        ("map.tileset", "수", 1, "0~7", "타일셋 번호. 0 Badlands, 1 Space, 2 Installation, 3 Ashworld, 4 Jungle, 5 Desert, 6 Ice, 7 Twilight. 2 는 물자와 건물을 놓을 바닥이 없어 못 쓴다"),
        ("map.size", "목록", 1, "[가로, 세로] 타일", "96, 128, 192, 256 중에서. 96x128 보다 넓게"),
        ("map.ground", "수", 1, "지형 번호", "맵 전체에 먼저 까는 바닥. 밑그림의 `.` 이 이 바닥이다. `sketch.py types 타일셋` 으로 번호를 본다"),
        ("map.legend", "표", 1, '{"글자": 지형 번호}', "밑그림 글자가 어떤 지형인지. `.` 은 `ground` 와 같은 번호로 적는다"),
        ("map.order", "글", 1, "글자를 이어 적음", "칠하는 차례. 뒤 글자가 앞 글자의 가장자리를 덮는다. 여기 없는 글자는 칠하지 않는다"),
        ("map.rows", "목록", 1, "파일 이름 또는 글 목록", "밑그림. 글자 하나가 2x2 타일이다. 파일이면 설계 파일 옆에 두고, `;` 로 시작하는 줄은 건너뛴다"),
        ("map.street", "목록", 1, "[x0, y0, x1, y1] 타일", "거리. 좀비가 나오고 아침에 사라지는 네모다. 상점과 소굴은 빼고 적는다"),
        ("map.seed", "수", 1, "정수", "물자와 장식 자리를 정하는 씨앗. 바꾸면 자리가 바뀐다"),
        ("map.flat.*", "글", 0, '{"글자": "지형 이름"}', "반듯하게 칠할 글자. 길과 마당처럼 가장자리가 곧은 바닥에 쓴다. `order` 의 지형보다 나중에 칠한다. `없음` 은 못 걷는 검은 칸"),
        ("map.city.rooms", "수", 0, "개수", "거리에 바라는 방의 수. `rooms` 를 쓰면 이 네 칸을 꼭 적는다. 그린 것이 이보다 적으면 거절한다"),
        ("map.city.locked", "수", 0, "0~1", "문을 부숴야 들어가는 방의 몫. 0 이면 다 열린 마을, 1 이면 다 잠긴 도시. 그린 것이 0.15 넘게 다르면 거절한다"),
        ("map.city.open", "수", 0, "0~1", "12x12칸 넘게 트인 땅이 거리에서 차지해도 되는 몫. 골목뿐인 도시면 0.05, 큰 광장이나 호숫가가 있으면 그만큼 올린다"),
        ("map.city.indoors", "수", 0, "0~1", "물자와 동료를 방 안에 두는 몫. 나머지는 길에 놓인다. 방에 자리가 모자라면 길로 나온다"),
        ("map.floor", "글", 0, "지형 이름", "방의 바닥. 물자를 놓을 수 있는 지형이어야 한다. `rooms` 를 쓰면 적는다"),
        ("map.step", "글", 0, "지형 이름", "문 자리의 바닥. 방 바닥과 달라야 문이 어디인지 보인다"),
        ("map.rooms[].box", "목록", 2, "[x, y, 너비, 높이] 타일", "방 하나. `map.rooms` 에는 목록 대신 `sketch.py` 의 City 가 낸 파일 이름을 적어도 된다. 벽까지 넣은 크기다. x 와 너비는 짝수. 벽은 위·옆이 1칸, 아래가 2칸이다. 8~20 x 7~12 가 좋다"),
        ("map.rooms[].doors[]", "목록", 0, '["n s w e", 거리] 또는 뒤에 "open"', "문. 왼쪽 위 모서리에서 그만큼 떨어진 데에 낸다. 위아래 문은 3x2, 옆문은 2x2 다. `open` 을 붙이면 처음부터 열려 있다"),
        ("map.rooms[].inner[]", "목록", 0, "[x, y, 너비, 높이] 타일", "방 안의 칸막이나 진열대"),
        ("map.rooms[].floor", "글", 0, "지형 이름", "이 방만 다른 바닥"),
        ("map.rooms[].look", "수", 0, "벽 무늬 번호", "이 방만 다른 벽. Badlands 는 3·4 가 유리, 7·8 이 붉은 벽이다"),
        ("map.rooms[].name", "글", 0, "", "거절할 때 부르는 이름. 맵에는 안 나온다"),
        ("map.doors.wide", "글", 0, "3x2 건물", "위아래 문을 막는 건물. `barricade` 와 같은 건물을 쓰면 부순 문을 수리 로봇으로 다시 막을 수 있다"),
        ("map.doors.side", "글", 0, "2x2 건물", "옆문을 막는 건물"),
        ("map.doors.name", "글", 0, "10자 안팎", "맵에 보일 문의 이름. `wide` 가 `barricade` 와 같은 건물이면 그 이름을 쓴다"),
        ("map.doors.hp", "수", 0, "100~250", "문의 체력"),
        ("map.furniture.*", "수", 0, "개수", "2x2 건물 이름마다 방 안 벽에 붙여 놓을 수. 부서지지 않는다. 이름은 `prop_names` 에 적는다"),
        ("map.lanes[]", "목록", 0, "[x0, y0, x1, y1] 타일", "길 가운데 점선. 타일셋 0 에서만 그려진다"),
        ("map.signs[]", "목록", 0, "[장식 번호, x, y]", "자리를 정해 놓는 장식(간판, 나무). 번호는 `splash-cli doodad catalogue` 로 본다. 길을 막지 않게 놓는다"),
        ("map.open_field", "참거짓", 0, "true", "방 없이 벌판으로 만들 때만 적는다"),
        ("map.decor.*", "목록", 0, '[개수, 가장 큰 칸 수] 또는 뒤에 "solid"', "지형 이름마다 흩을 장식. `solid` 는 벽 위에만 쓴다(못 지나가는 장식도 고른다)"),
    ]),
    ("자리 (모두 타일 좌표 `[x, y]`)", [
        ("starts[]", "자리", 1, "사람 수만큼", "흩어진 시작 자리. 서로 14칸 넘게 뗀다"),
        ("rescue", "자리", 1, "거리 가운데", "구조 자리. 비콘이 처음부터 놓이고 늘 보인다. 둘레 3칸은 비워 둔다"),
        ("gates[]", "자리", 1, "6~13곳", "좀비가 나오는 자리. 거리 가장자리 8칸 안, 네 방향에 다"),
        ("chase", "수", 0, "안 적는 것이 원본", "안 적으면 좀비가 저마다 사람을 골라 찾아간다(원본). 5~12초를 적으면 그 대신 떼를 한 사람씩 돌아가며 보내고, 이 간격으로 다시 쫓게 한다"),
        ("sight", "수", 0, "20~30 타일", "`chase` 를 적었을 때만. 좀비가 가까운 사람을 바로 쫓는 네모의 한 변"),
    ]),
    ("유닛", [
        ("units.*", "글", 1, "스타 유닛 이름", "역할 이름 → 유닛. `hero shopper upgrader rescue cash ammo food heal cure` 는 꼭 있어야 한다. 나머지 이름은 마음대로 짓는다. `upgrader` 와 `barricade` 는 주인공과 일꾼에 안 맞으면 맞는 건물로 바뀐다"),
        ("names.*", "글", 1, "10자 안팎", "역할마다 맵에 보일 이름. `units` 의 모든 역할에 적는다"),
        ("recruits", "목록", 1, "역할 이름 2개 넘게", "거리에서 만나 합류하는 동료"),
        ("foes", "목록", 1, "역할 이름 3개 넘게", "적"),
        ("biters", "목록", 1, "`foes` 가운데", "붙어 있으면 감염시키는 적"),
        ("final_form", "글", 1, "역할 이름", "감염을 못 고친 사람이 죽은 자리에 나오는 적"),
        ("stats.*.hp", "수", 1, "체력", "역할마다. 줍는 물건과 지뢰에는 안 적는다. **유닛 종류마다 하나뿐이다**"),
        ("stats.*.armor", "수", 0, "0~5", "방어력. 안 적으면 0"),
        ("stats.*.cost", "수", 0, "미네랄", "`barricade` 에만 쓴다. 일꾼이 짓는 값"),
        ("stats.*.build", "수", 0, "초", "`barricade` 에만 쓴다. 짓는 시간"),
    ]),
    ("시간", [
        ("clock.timer", "수", 1, "35~75분, 5의 배수", "**화면 시계가 시작하는 값.** 60 이면 60:00 에서 시작해 실제로는 약 40분 걸린다"),
        ("clock.day", "수", 1, "90~270초", "낮 하나의 길이. 판이 낮에서 시작한다"),
        ("clock.night", "수", 1, "90~270초", "밤 하나의 길이. 구조대는 밤에 와야 한다"),
        ("clock.soon", "수", 1, "1~10분", "구조대가 오기 몇 분 전에 알릴지. `rescue_soon` 의 `{분}` 이 된다"),
    ]),
    ("시작과 물자", [
        ("start.money", "수", 1, "200~500", "처음 돈(미네랄)"),
        ("start.ammo", "수", 1, "첫 밤 `cap` 의 8~11배", "처음 탄약(가스)"),
        ("start.food", "수", 1, "판 전체에 먹을 양의 15~20%", "처음 식량(순위표)"),
        ("start.ammo_warn", "수", 1, "15~20", "탄약이 이만큼 남으면 `low_ammo` 를 알린다"),
        ("start.food_warn", "수", 1, "100~130", "식량이 이만큼 남으면 `low_food` 를 알린다"),
        ("hunger", "수", 1, "0.4~1.5초", "식량이 1 주는 데 걸리는 시간. 클수록 느리다"),
        ("pickups.cash", "목록", 1, "수 네 개", "돈 하나를 주웠을 때의 양. 넷 가운데 하나가 나온다"),
        ("pickups.ammo", "목록", 1, "수 네 개", "탄약 하나"),
        ("pickups.food", "목록", 1, "수 네 개", "식량 하나"),
    ]),
    ("동네와 물건", [
        ("areas[].name", "글", 1, "", "동네 이름. 거절할 때 이 이름으로 알려 준다. 맵에는 안 나온다"),
        ("areas[].box", "목록", 1, "[x0, y0, x1, y1]", "이 네모 안에서 갈 수 있는 자리에 골고루 놓인다. 소굴의 물자는 그 소굴의 `box` 안에 든 네모로 적는다"),
        ("areas[].items.*", "수", 1, "개수", "`cash ammo food heal cure` 를 몇 개씩"),
        ("areas[].recruits.*", "수", 0, "명", "동료를 몇 명씩"),
        ("areas[].foes.*", "수", 0, "마리", "처음부터 있는 적. 소굴에만 둔다"),
        ("boxes[].unit", "글", 1, "건물 이름", "부수면 물건이 나오는 건물. 종류는 셋까지, 폭탄으로 여는 창고는 따로 하나"),
        ("boxes[].at", "자리", 1, "", "건물 자리"),
        ("boxes[].drop.*", "수", 1, "개수", '나오는 물건. `{"food": 4}` 면 식량 네 개가 그 자리에 나온다. 맵 구석의 막힌 땅에 미리 놓아 두었다가 옮긴다. `cash ammo food heal cure` 를 쓴다'),
        ("box_names.*", "목록", 1, '["이름", 체력]', "`boxes` 에 쓴 건물 종류마다. 체력 120~300. 1000 을 넘기면 **폭탄으로 여는 창고**가 된다(원본은 체력 3500, 방어력 5). 세 번째 칸에 방어력을 적어도 된다"),
        ("props[].unit", "글", 2, "건물 이름", "부술 수 없는 건물. 길을 가르거나 동네를 알아보게 한다"),
        ("props[].at", "자리", 2, "", "건물 자리"),
        ("prop_names.*", "글", 1, "10자 안팎", "`Terran Beacon`(상점·소굴·구조 자리의 비콘), `Mineral Field (Type 1)`(비콘 아래에 놓여 남은 양으로 값을 보여 주는 미네랄. `값` 처럼 짓는다), `props` 에 쓴 건물 종류마다 맵에 보일 이름. `settings` 에 적은 건물은 빼도 된다"),
        ("settings[].unit", "글", 2, "유닛 이름", "역할이 없는 유닛(`props`, 견본)의 이름과 체력"),
        ("settings[].name", "글", 2, "", "맵에 보일 이름"),
        ("settings[].hp", "수", 2, "", "체력"),
        ("settings[].armor", "수", 0, "", "방어력"),
    ]),
    ("소굴", [
        ("dens[].name", "글", 2, "", "맵에 보이는 이름. `den_in` 의 `{이름}` 이 된다"),
        ("dens[].door", "자리", 2, "거리 쪽 비콘", "밟으면 `inside` 로 간다"),
        ("dens[].outside", "자리", 2, "`door` 에서 4칸 넘게", "나왔을 때 서는 자리"),
        ("dens[].inside", "자리", 2, "소굴 안", "들어갔을 때 서는 자리"),
        ("dens[].exit", "자리", 2, "`inside` 에서 4칸 넘게", "소굴 안의 비콘. 밟으면 `outside` 로 간다"),
        ("dens[].nest", "자리", 2, "소굴 안", "적이 나오는 자리"),
        ("dens[].box", "목록", 2, "[x0, y0, x1, y1]", "소굴 전체. `map.street` 와 겹치지 않는다"),
        ("dens[].pack.every", "수", 2, "6~12초", "안에 사람이 있는 동안 이 간격으로 나온다"),
        ("dens[].pack.cap", "수", 2, "8~12", "안에 적이 이보다 많으면 안 나온다"),
        ("dens[].pack.foes.*", "수", 2, "마리", '한 번에 나오는 적. `{"dog": 2}`'),
    ]),
    ("밤", [
        ("nights[].cap", "수", 1, "혼자일 때의 수", "혼자일 때 거리에 함께 있을 수 있는 적의 수. 사람이 늘면 `scale.by` 배로 는다"),
        ("nights[].every", "수", 1, "9~14초", "떼가 나오는 간격. 혼자면 한 번에 한 무리, 사람이 늘면 무리도 는다"),
        ("nights[].pack.*", "수", 1, "마리", '떼 하나. `{"walker": 2, "dog": 1}`'),
        ("nights[].special.*", "수", 0, "마리", "그 밤이 시작할 때 한 번 나오는 적. 사람이 늘면 무리 수만큼 더 나온다"),
        ("nights[].warn", "글", 0, "한 문장", "그 밤에 새로 나오는 적과 대처법"),
    ]),
    ("감염·지원금·장비·부활", [
        ("infection.contact", "수", 1, "3~15초", "`biters` 와 이만큼 붙어 있으면 감염된다"),
        ("infection.time", "수", 1, "90~360초", "감염되고 죽기까지. `infected` 의 `{초}` 가 된다"),
        ("infection.warn", "수", 1, "30~70초", "이만큼 남으면 한 번 더 알린다. `sick_warn` 의 `{초}` 가 된다"),
        ("stipend.amount", "수", 1, "80~150", "지원금 한 단계의 돈"),
        ("stipend.every", "수", 1, "100~240초", "지원금이 들어오는 간격"),
        ("stipend.max", "수", 1, "3~15", "가장 높은 단계"),
        ("upgrade.weapon", "수", 1, "미네랄", "공격 한 단계의 값. 단계가 올라도 같다"),
        ("upgrade.armor", "수", 1, "미네랄", "방어 한 단계의 값. 단계가 올라도 같다"),
        ("upgrade.start", "수", 0, "안 적으면 0", "몇 단계에서 시작하나"),
        ("upgrade.levels", "수", 0, "안 적으면 255", "몇 단계까지 올리나"),
        ("upgrade.why", "글", 0, "까닭", "`start` 나 `levels` 를 바꾼 까닭. 사용자가 그렇게 말했으면 그 말을 적는다. 쉬워질까 봐 막지 않는다. 맵에는 안 나온다"),
        ("upgrade.seconds", "수", 0, "안 적으면 바로", "한 단계에 걸리는 시간. 안 적으면 누르자마자 끝난다. 1초를 넘기면 `slow` 도 적는다"),
        ("upgrade.slow", "글", 0, "까닭", "기다리게 하는 것이 이 컨셉에 왜 필요한가. 맵에는 안 나온다. 1초를 넘길 때만 적는다"),
        ("revive.cost", "수", 1, "장비 한 단계쯤", "두 번째부터의 부활 값. 첫 번은 공짜다"),
        ("revive.food", "수", 1, "300~400", "부활하면서 받는 식량"),
        ("revive.grace", "수", 0, "안 적는 것이 원본", "안 적으면 모두 죽는 순간 진다(원본). 20~90초를 적으면 그동안 아무나 부활하면 이어진다. `all_dead` 의 `{초}` 가 된다"),
    ]),
    ("상점", [
        ("shop.lobby", "자리", 1, "", "심부름꾼이 서 있는 자리"),
        ("shop.revive", "자리", 1, "", "부활 비콘"),
        ("shop.desks[]", "자리", 1, "사람 수만큼", "사람마다 하나씩 받는 장비 건물(4x3 을 놓을 만한 자리). 주인공의 계열에 맞는 건물이 놓인다"),
        ("shop.labs[]", "자리", 0, "사람 수만큼", "장비를 2단계부터 올리는 데 필요한 건물(테란 Terran Science Facility, 저그 Zerg Hive, 프로토스 Protoss Templar Archives. 4x3 을 놓을 만한 자리). 거리 밖에 둔다. `upgrade.levels` 가 2 이상이면 꼭 적고, 이름은 `prop_names` 에 적는다"),
        ("shop.items[].key", "글", 1, "영문", "물건을 가리키는 이름. 겹치면 안 된다"),
        ("shop.items[].at", "자리", 1, "", "비콘 자리. 두 칸 위에 견본 유닛이 서므로 위쪽 3칸을 비운다"),
        ("shop.items[].label", "글", 1, "10자 안팎", "비콘 곁에 처음 가면 한 번 뜨는 이름. 양까지 적는다(`식량 180`)"),
        ("shop.items[].cost", "수", 1, "미네랄", "값. 비콘 아래에 이만큼 든 미네랄이 놓인다. 글로는 안 적는다"),
        ("shop.items[].give.*", "수", 1, "양", '주는 것. `{"food": 170}` 식량 170, `{"ammo": 50}` 탄약 50발, `{"heal": 1}` 모두 치료, `{"cure": 1}` 감염 치료, '
         '`{"stipend": 1}` 지원금 한 단계, `{"cash": 100}` 돈, `{"bomb": 1}` 폭탄, `{"역할": 2}` 그 역할의 유닛 2기'),
        ("shop.items[].bought", "글", 1, "한 문장", "샀을 때 나오는 글"),
        ("shop.items[].limit", "수", 0, "", "한 사람이 살 수 있는 수. 안 적으면 끝없이 산다"),
        ("shop.items[].hold", "수", 0, "1", "지금 이만큼 갖고 있으면 안 팔린다. 잃으면 다시 산다. 원본의 로봇은 1"),
        ("shop.items[].sign", "글", 0, "유닛 이름", "견본으로 세울 유닛. 안 적으면 파는 것 그대로다. 지뢰는 꼭 적는다"),
    ]),
    ("소리", [
        ("sounds.*", "목록", 1, '["경로", 밀리초]', "아래 열두 가지를 모두 적는다. 스타에 원래 있는 소리만 쓴다"),
    ]),
    ("글", [
        ("title", "글", 1, "", "맵 이름"),
        ("description", "글", 1, "두 문장", "방 목록에 보이는 설명"),
        ("objectives", "글", 1, "네다섯 줄", "임무 목표 창. 이기는 조건은 `{초록}`, 지는 조건은 `{빨강}`, 제목은 `{노랑}` 으로 칠한다(하나라도 없으면 거절)."),
        ("briefing", "목록", 1, "글 5~6개", "시작 전 화면. 하나에 7초씩 보인다"),
        ("leaderboard", "글", 1, "6자쯤", "순위표 이름. 숫자는 식량이다"),
        ("forces.survivors", "글", 1, "", "사람 편 이름"),
        ("forces.infected", "글", 1, "", "좀비 편 이름"),
        ("messages.*", "글", 1, "한두 문장", "아래를 모두 적는다. `all_dead` 만은 `revive.grace` 를 적었을 때 쓴다"),
    ]),
    ("폭탄과 건설 (원본에 늘 있는 장치다. 빼려면 `without` 에 까닭을 적는다)", [
        ("bomb.unit", "글", 3, "줍는 물건 유닛", "상점에서 파는 폭탄. 산 사람 발밑에 놓이고 조금 뒤 둘레의 모든 것(문, 건물, 좀비, 동료, 나까지)을 없앤다. `Khaydarin Crystal`, `Young Chrysalis`, `Psi Emitter` 처럼 트리거로 만들 수 있고 다른 데 안 쓴 것"),
        ("bomb.name", "글", 3, "10자 안팎", "폭탄의 이름"),
        ("bomb.size", "수", 3, "3~6 타일", "터지는 네모의 한 변. 원본은 4"),
        ("bomb.fuse", "수", 3, "5~12초", "놓이고 터지기까지. 원본은 시계로 8초쯤"),
        ("bomb.text.tick", "글", 3, "한 문장", "터지기 3초 앞. 물러나라는 것"),
        ("bomb.text.busy", "글", 3, "한 문장", "앞에 산 것이 아직 안 터졌는데 또 사려 함"),
        ("bomb.text.goal", "글", 0, "한 줄", "임무 목표 창에 더할 줄"),
        ("build.item.unit", "글", 3, "줍는 물건 유닛", "설계도로 쓸 물건. 다른 다섯 물건과 색이 달라야 한다"),
        ("build.item.name", "글", 3, "10자 안팎", "설계도의 이름"),
        ("build.where.*", "수", 3, "개수", "`areas` 의 이름마다 설계도를 몇 개. 한 사람이 하나씩만 줍는다. 원본은 여섯 명에 열다섯 개를 온 도시에 흩었다. 모자라게 두면 누가 주울지 정하게 된다"),
        ("build.builder", "글", 3, "역할 이름", "짓는 일꾼 역할. `Terran SCV` 는 벙커와 감시탑을, `Protoss Probe` 는 파일런 곁에 포톤 캐논을 짓는다. 주인공과 종족이 달라도 된다. 원본은 상점에서 처음부터 판다"),
        ("build.free", "수", 0, "0~2기", "설계도를 주울 때 함께 오는 일꾼. 원본은 없다. 상점에서 일꾼을 안 팔면 1 이상"),
        ("build.unlock[]", "자리", 0, "사람 수만큼", "주운 사람에게 넘어가 버튼을 여는 건물(SCV 는 배럭 4x3, 탐사정은 포지 3x2)을 세워 둘 자리. 거리와 소굴 밖, 아무도 못 가는 땅. 이름은 `prop_names` 에 적는다. 장비 건물이 이미 포지면 안 적는다"),
        ("build.shelter.name", "글", 3, "10자 안팎", "설계도를 주우면 짓는 것의 이름. 옛 이름 `build.bunker` 로 적어도 된다"),
        ("build.shelter.hp", "수", 3, "300~3000", "벙커 체력. 떼가 다 붙으면 1초에 100~200 씩 깎인다"),
        ("build.shelter.armor", "수", 0, "0~3", "벙커 방어력. 안 적으면 0"),
        ("build.shelter.cost", "수", 3, "100~600 미네랄", "벙커 값"),
        ("build.shelter.ammo", "수", 0, "0~60", "벙커를 지을 때 드는 탄약(가스). 안 적으면 0"),
        ("build.shelter.build", "수", 3, "10~60초", "짓는 시간"),
        ("build.shelter.limit", "수", 0, "1~2개", "한 사람이 함께 가질 수 있는 수. 원본은 끝이 없다. 부서지면 다시 짓는다"),
        ("build.tower", "표", 0, "", "감시탑(Terran Missile Turret). SCV 만 짓는다. 땅의 적은 못 쏘고 멀리 본다. 설계도가 없어도 로봇만 있으면 짓는다. 빼도 된다"),
        ("build.tower.name", "글", 3, "10자 안팎", "감시탑 이름. 공격한다고 읽히지 않게 짓는다"),
        ("build.tower.hp", "수", 3, "80~400", "체력"),
        ("build.tower.armor", "수", 0, "0~3", "방어력"),
        ("build.tower.cost", "수", 3, "50~300 미네랄", "값"),
        ("build.tower.build", "수", 3, "5~60초", "짓는 시간"),
        ("build.tower.limit", "수", 0, "1~4개", "한 사람이 함께 가질 수 있는 수. 원본은 끝이 없다. 넘치면 하나를 헐고 값을 돌려준다"),
        ("build.text.goal", "글", 3, "한 줄", "임무 목표 창에 더할 줄"),
        ("build.text.briefing", "글", 3, "한두 줄", "시작 전 화면에 더할 글"),
        ("build.text.got", "글", 3, "한두 문장", "설계도를 주움. 이제 벙커를 지을 수 있다는 것. 감시탑은 로봇만 있으면 처음부터 지으니 여기 적지 않는다(`text.locked` 를 쓰면 적어도 된다)"),
        ("build.text.locked", "글", 0, "한 문장", "적으면 설계도를 줍기 전에는 일꾼을 안 판다. 원본은 처음부터 판다"),
        ("build.text.again", "글", 3, "한 문장", "이미 주운 사람이 다른 설계도에 다가감. 남을 위해 둔다는 것"),
        ("build.text.shelter_full", "글", 0, "한 문장", "벙커를 다 지음. `shelter.limit` 을 쓰면 꼭"),
        ("build.text.tower_full", "글", 0, "한 문장", "감시탑이 넘쳐 하나를 헐고 돈을 돌려줌. `tower.limit` 을 쓰면 꼭"),
        ("without.*", "글", 0, "한 문장", "`bomb` 이나 `build` 를 뺀 까닭, 자리를 여섯보다 줄인 까닭(`seats`). 사용자가 빼 달라고 했거나 컨셉에 안 맞을 때만 적는다. 맵에는 안 나온다"),
    ]),
    ("선택 항목 (안 적으면 꺼진다. 뜻과 고르는 법은 NOTES.md 의 \"선택 항목\")", [
        ("options.core", "표", 0, "", "소굴 부수기. 소굴의 핵을 부수면 구조대가 오기 전에 이긴다"),
        ("options.core.den", "글", 3, "`dens` 의 이름", "핵이 있는 소굴"),
        ("options.core.at", "자리", 3, "그 소굴 안", "핵의 자리. `inside` 에서 걸어서 10칸 넘게"),
        ("options.core.unit", "글", 3, "저그·프로토스 건물", "핵으로 쓸 건물. 쏘지 않고, 애벌레가 안 나오고, 다른 데 안 쓴 것. `Overmind Cocoon`, `Zerg Cerebrate`, `Mature Crysalis`, `Stasis Cell/Prison` 등"),
        ("options.core.name", "글", 3, "10자 안팎", "핵의 이름"),
        ("options.core.hp", "수", 3, "500~30000", "체력. 몇 명이 하든 같다"),
        ("options.core.armor", "수", 3, "0~100", "방어력. 이것이 처음 장비를 막는다. 처음 공격력(기본 피해 + 오르는 값 x 3)만큼 준다"),
        ("options.core.reach", "수", 3, "주인공 사거리 + 2 넘게, 16칸까지", "핵에서 이만큼 안에 사람이 있으면 지키는 적이 나온다"),
        ("options.core.guard.at", "자리", 3, "그 소굴 안", "지키는 적이 나오는 자리"),
        ("options.core.guard.every", "수", 3, "4~20초", "나오는 간격. 몇 명이 와 있든 같다"),
        ("options.core.guard.cap", "수", 3, "4~20", "소굴 안의 적이 이만큼이면 더 안 나온다. 같이 간 사람끼리 나눠 맡는다"),
        ("options.core.guard.foes.*", "수", 3, "마리", "한 번에 나오는 적"),
        ("options.core.text.goal", "글", 3, "한 줄", "임무 목표 창에 더할 줄. 이기는 길이 둘이라는 것"),
        ("options.core.text.briefing", "글", 3, "한두 줄", "시작 전 화면에 더할 글. 처음 총으로는 안 된다는 것"),
        ("options.core.text.found", "글", 3, "한두 문장", "핵 둘레에 처음 들어감. 총을 올려야 한다는 것"),
        ("options.core.text.win", "글", 3, "한 문장", "핵을 부숴 모두 이김"),
        ("options.eud_gear", "표", 0, "", "무기와 방탄복을 건물에서 줍기. 주우면 그 사람의 공격이나 방어가 한 단계 오른다. **EUD 를 쓴다. 사용자가 원할 때만 켠다**"),
        ("options.eud_gear.weapon.unit", "글", 0, "줍는 물건 유닛", "주우면 공격이 오르는 물건. 다른 물건과 색이 달라야 한다. `weapon` 과 `vest` 가운데 하나만 적어도 된다"),
        ("options.eud_gear.weapon.name", "글", 0, "10자 안팎", "맵에 보일 이름"),
        ("options.eud_gear.weapon.where.*", "수", 0, "개수", '`areas` 의 이름마다 몇 개. `{"경찰서": 3}`. 소굴에 두면 들어갈 까닭이 된다'),
        ("options.eud_gear.vest.unit", "글", 0, "줍는 물건 유닛", "주우면 방어가 오르는 물건"),
        ("options.eud_gear.vest.name", "글", 0, "10자 안팎", "맵에 보일 이름"),
        ("options.eud_gear.vest.where.*", "수", 0, "개수", "`areas` 의 이름마다 몇 개"),
        ("options.eud_gear.bay", "참거짓", 3, "true 또는 false", "돈으로 올리는 장비 건물도 둘지. false 면 주워서만 오른다"),
        ("options.eud_gear.text.description", "글", 3, "한 문장", "맵 설명 뒤에 붙는 글. EUD 를 쓴다고 적는다"),
        ("options.eud_gear.text.goal", "글", 3, "한 줄", "임무 목표 창에 더할 줄"),
        ("options.eud_gear.text.briefing", "글", 3, "한두 줄", "시작 전 화면에 더할 글"),
        ("options.eud_gear.text.got_weapon", "글", 0, "한 문장", "무기를 주웠을 때. `weapon` 을 쓰면 적는다"),
        ("options.eud_gear.text.got_vest", "글", 0, "한 문장", "방탄복을 주웠을 때. `vest` 를 쓰면 적는다"),
        ("options.eud_night", "표", 0, "", "밤에 시야 줄이기. **EUD 를 쓴다. 사용자가 원할 때만 켠다**"),
        ("options.eud_night.sight", "수", 3, "4~8타일", "밤의 시야. 쏘는 적의 사거리보다 짧으면 안 되고, 주인공의 낮 시야보다 2 이상 짧아야 한다"),
        ("options.eud_night.units[]", "글", 3, "역할 이름", "밤에 시야가 줄 역할. 주인공은 꼭. 하나쯤 빼 두면 밤에 앞을 봐 주는 동료가 된다"),
        ("options.eud_night.text.description", "글", 3, "한 문장", "맵 설명 뒤에 붙는 글. EUD 를 쓴다고 적는다"),
        ("options.eud_night.text.goal", "글", 3, "한 줄", "임무 목표 창에 더할 줄"),
        ("options.eud_night.text.briefing", "글", 3, "한두 줄", "시작 전 화면에 더할 글"),
        ("options.eud_night.text.dusk", "글", 3, "한두 문장", "첫 밤이 됨. 시야가 줄었다는 것과 누가 멀리 보는지"),
    ]),
    ("더 얹을 때만", [
        ("locations[].name", "글", 2, "", "추가 트리거에서 쓸 로케이션"),
        ("locations[].at", "자리", 2, "", "가운데"),
        ("locations[].size", "목록", 2, "[가로, 세로] 타일", "크기"),
        ("extra_units[].unit", "글", 2, "유닛이나 역할 이름", "미리 놓을 유닛"),
        ("extra_units[].at", "자리", 2, "", "자리"),
        ("extra_units[].owner", "수", 2, "1~12", "주인. 7 상점, 8 좀비, 12 중립"),
    ]),
]

SOUNDS = [
    ("pick", "물건을 주움, 지원금", ["sound\\Misc\\Button.wav", 300]),
    ("medic", "치료", ["sound\\Terran\\Medic\\TMdRdy00.wav", 1500]),
    ("join", "동료 합류, 부활", ["sound\\Misc\\TRescue.wav", 1500]),
    ("warn", "탄약·식량이 적음, 모두 죽음", ["sound\\Misc\\Buzz.wav", 800]),
    ("sick", "감염됨", ["sound\\Misc\\ZPwrDown.wav", 1500]),
    ("dead", "죽음", ["sound\\Misc\\TPwrDown.wav", 2500]),
    ("deny", "돈과 상관없이 살 수 없음(이미 가짐 등)", ["sound\\Misc\\Buzz.wav", 600]),
    ("buy", "물건을 삼", ["sound\\Misc\\Transmission.wav", 400]),
    ("night", "밤이 됨", ["sound\\Zerg\\ZERGLING\\ZZeRdy00.wav", 1500]),
    ("day", "아침이 됨", ["sound\\Misc\\PRescue.wav", 3000]),
    ("boom", "폭탄이 터짐", ["sound\\Misc\\explolrg.wav", 1500]),
    ("rescue", "구조대 알림, 도착, 탑승", ["sound\\Terran\\Dropship\\TDrRdy00.wav", 1500]),
]

# (칸, 언제 무엇을 알리나, 꼭 넣을 자리, 넣어도 되는 자리)
MESSAGES = [
    ("start", "첫 화면. 지금 할 일과 상점이 어디인지", (), ()),
    ("day", "아침이 됨. 거리의 좀비가 죽는다", (), ()),
    ("night", "밤이 됨. `{밤}` 은 몇 번째 밤인지", ("밤",), ()),
    ("got_cash", "돈을 주움. `{수}` 는 양", ("수",), ()),
    ("got_ammo", "탄약을 주움", ("수",), ()),
    ("got_food", "식량을 주움", ("수",), ()),
    ("got_heal", "치료 물건을 주움. 동료까지 다 낫는다", (), ()),
    ("got_cure", "감염됐을 때 치료제를 주움", (), ()),
    ("cure_later", "멀쩡할 때 치료제에 다가감. 안 줍는 까닭", (), ()),
    ("joined", "동료가 합류함. `{이름}` 은 동료 이름", ("이름",), ()),
    ("low_ammo", "탄약이 `start.ammo_warn` 만큼 남음", (), ("수",)),
    ("no_ammo", "탄약이 0. 공격이 안 된다", (), ()),
    ("ammo_back", "탄약이 다시 생김", (), ()),
    ("low_food", "식량이 `start.food_warn` 만큼 남음", (), ("수",)),
    ("starved", "굶어 죽음", (), ()),
    ("infected", "감염됨. `{초}` 는 `infection.time`", ("초",), ()),
    ("sick_warn", "감염으로 죽기 직전. `{초}` 는 `infection.warn`", ("초",), ()),
    ("turned", "못 고쳐 죽음", (), ()),
    ("dead", "죽음. 부활하는 법을 적는다", (), ()),
    ("revived", "부활함. `{수}` 는 받은 식량", (), ("수",)),
    ("shop_tag", "심부름꾼이 비콘 곁에 처음 갔을 때 한 번. 무엇을 파는지. `{이름}` 은 물건의 `label`. 값은 안 적는다(비콘 아래 미네랄에 있다)", ("이름",), ()),
    ("revive_tag", "심부름꾼이 부활 비콘 곁에 처음 갔을 때 한 번. 언제 쓰는지와 첫 번은 공짜라는 것. 값은 안 적는다", (), ()),
    ("no_need", "지금은 살 까닭이 없음(감염되지 않았는데 치료제 등)", (), ()),
    ("sold_out", "살 수 있는 수를 다 삼", (), ()),
    ("dead_shop", "죽은 채로 물건을 사려 함", (), ()),
    ("stipend", "지원금이 들어옴", ("수",), ()),
    ("den_in", "소굴에 들어감. 안에서 계속 나온다는 것", (), ("이름",)),
    ("den_out", "소굴에서 나옴", (), ("이름",)),
    ("rescue_soon", "구조대가 곧 옴. `{분}` 은 `clock.soon` (화면 시계의 분)", ("분",), ()),
    ("rescue", "구조대가 옴", (), ()),
    ("all_dead", "모두 죽음. `revive.grace` 를 적었을 때만 쓴다. `{초}` 는 그 값", ("초",), ()),
    ("boarded", "구조대에 탐", (), ()),
    ("win", "이김", (), ()),
    ("lose", "짐", (), ()),
]

ROWS = [row for _title, rows in PARTS for row in rows]


def is_kind(v, kind):
    number = isinstance(v, (int, float)) and not isinstance(v, bool)
    return {"참거짓": isinstance(v, bool), "글": isinstance(v, str), "수": number, "목록": isinstance(v, list), "표": isinstance(v, dict),
            "자리": isinstance(v, list) and len(v) == 2 and all(isinstance(x, int) for x in v)}[kind]


def reach(v, steps, where=""):
    """칸 이름을 따라가 (실제 자리, 값) 을 모두 낸다. 중간이 없으면 MISSING 이다."""
    if not steps:
        yield where, v
        return
    step, rest = steps[0], steps[1:]
    if step == "*":
        for k, x in v.items() if isinstance(v, dict) else ():
            yield from reach(x, rest, f"{where}.{k}")
    elif step.endswith("[]"):
        part = v.get(step[:-2], MISSING) if isinstance(v, dict) else MISSING
        name = f"{where}.{step[:-2]}" if where else step[:-2]
        if not isinstance(part, list):
            yield name, MISSING
            return
        for i, x in enumerate(part):
            yield from reach(x, rest, f"{name}[{i}]")
    else:
        part = v.get(step, MISSING) if isinstance(v, dict) else MISSING
        name = f"{where}.{step}" if where else step
        if part is MISSING:
            yield name, MISSING
        else:
            yield from reach(part, rest, name)


def check(d):
    """빠진 칸, 종류가 틀린 칸, 모르는 칸을 한꺼번에 낸다."""
    no, known = [], {}
    for path, kind, need, values, _why in ROWS:
        steps = path.split(".")
        for i, s in enumerate(steps):
            known.setdefault(".".join(steps[:i]), set()).add(s.replace("[]", ""))
        for where, v in reach(d, steps):
            if v is MISSING:
                if need == 3:
                    off = where in ("options", "build", "bomb", "options.core", "options.eud_night", "options.eud_gear", "build.tower")     # 안 켠 항목
                    if not off:
                        no.append(f"{where} 가 없습니다 (켠 선택 항목에는 꼭 적습니다. {kind}{', ' + values if values else ''}).")
                elif (need == 1 or need == 2 and "[" in where) and not (path.startswith("areas[]") and path.endswith(".*")):
                    no.append(f"{where} 가 없습니다 ({kind}{', ' + values if values else ''}).")
            elif not is_kind(v, kind):
                no.append(f"{where} 는 {kind}{'(' + values + ')' if values else ''} 로 적습니다. 지금은 {str(v)[:40]} 입니다.")
    for path, names in known.items():
        if "*" in names:
            continue
        for where, v in reach(d, path.split(".") if path else []):
            for k in v if isinstance(v, dict) else ():
                if k not in names and not k.startswith("_"):
                    no.append(f"{where + '.' if where else ''}{k} 는 모르는 칸입니다. 쓸 수 있는 칸: {', '.join(sorted(names))}")
    return no


def table():
    out = ["# 설계 파일의 형식", "",
           "`form.py` 가 만드는 문서다. 손으로 고치지 않는다. 검사도 같은 표를 읽으므로, 빠진 칸이나 잘못 적은 칸은 한꺼번에 알려 준다.", "",
           "- **시간은 모두 화면 시계의 초다.** 화면 시계(Countdown Timer)는 실제보다 빨리 줄어든다. 시계 1초가 실제 0.672초, 시계 60분이 실제 약 40분이다.",
           "  플레이어는 시계를 보며 글을 읽으므로 글에도 이 숫자를 그대로 적는다. 다른 숫자를 적으면 거절된다.",
           "- 자리는 타일 좌표 `[x, y]` 이고 왼쪽 위가 `[0, 0]` 이다. 밑그림 글자 좌표의 두 배다. 건물은 가운데 타일로 적는다.",
           "- `[]` 는 목록의 칸마다, `*` 는 이름을 마음대로 짓는 칸이다. `_` 로 시작하는 칸은 읽지 않는다(메모용).", ""]
    for title, rows in PARTS:
        out += [f"## {title}", "", "| 칸 | 종류 | 꼭 | 쓸 수 있는 값 | 뜻 |", "| --- | --- | --- | --- | --- |"]
        out += [f"| `{p}` | {k} | {('', '예', '쓰면', '켜면')[need]} | {values} | {why} |" for p, k, need, values, why in rows] + [""]
        if title == "소리":
            out += ["아래 경로는 모두 설치본에 있는 것을 확인했다. 그대로 써도 되고, 같은 뜻의 다른 소리로 바꿔도 된다.",
                    "`splash-cli has-asset 설치폴더 경로` 로 있는지 본다. 없는 소리는 거절된다.", "",
                    "| 칸 | 언제 | 쓸 만한 값 |", "| --- | --- | --- |"]
            out += [f'| `sounds.{k}` | {when} | `["{v[0]}", {v[1]}]` |' for k, when, v in SOUNDS]
            out += ["", "표에는 `\\` 하나로 적었다. JSON 안에서는 `\\\\` 두 개로 적는다.", ""]
        if title == "글":
            out += ["`{초록}` 같은 색(기본·노랑·흰색·빨강·초록)과 줄바꿈 `|` 을 쓸 수 있다. 숫자는 `{수}` 같은 자리에 저절로 들어간다.", "",
                    "| 칸 | 언제, 무엇을 | 꼭 넣을 자리 | 넣어도 되는 자리 |", "| --- | --- | --- | --- |"]
            show = lambda names: " ".join(f"`{{{n}}}`" for n in names)
            out += [f"| `messages.{k}` | {why} | {show(must)} | {show(may)} |" for k, why, must, may in MESSAGES] + [""]
    return "\n".join(out).rstrip() + "\n"


if __name__ == "__main__":
    print(table(), end="")
