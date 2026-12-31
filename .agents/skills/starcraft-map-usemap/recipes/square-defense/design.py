"""설계 파일을 읽고 셈하고 거른다.

이 폴더의 코드에는 맵 하나의 구도·유닛·수치·글을 적지 않는다. 모두 설계 파일에서 온다.
설계에 무엇을 적는지는 NOTES.md 의 "새 맵을 설계하는 순서" 를 본다.
"""
from __future__ import annotations

import json
import os
import re
import string
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, *[os.pardir] * 5, "tools", "mapgen"))
import scmap  # noqa: E402

CliError = scmap.CliError
FPS = 1000 / 42                 # Fastest
TIMER = 0.672                   # 카운트다운 1 의 초
PASS = 2 / FPS                  # 하이퍼 트리거 한 바퀴의 초
START_LEVEL = 3                 # 강화는 3단계에서 시작한다. 그래야 2·3단계 요구 건물 없이 올릴 수 있다
SIZES = {1: "small", 2: "medium", 3: "large"}
KINDS = {1: "explosive", 2: "concussive", 3: "normal"}
FACTOR = {1: (.5, .75, 1), 2: (1, .5, .25), 3: (1, 1, 1)}      # 피해 형태 → 작은·중간·큰
PADS = {"shop": "Terran Beacon", "trade": "Zerg Beacon", "cash": "Terran Flag Beacon", "vendor": "Protoss Beacon"}
# 색 태그: 기본색, 노랑(알림·할 일·제목), 흰색(이름·숫자·가격), 빨강(경고·보스·패배), 초록(획득·성공·승리). recipes/README.md 의 색 표와 같다
COLORS = {"<d>": "\x02", "<y>": "\x03", "<w>": "\x04", "<r>": "\x06", "<g>": "\x07"}

# 강화 건물 → 그 건물에서 올리는 공격 업그레이드. 이 표에 없는 업그레이드를 쓰는 유닛은 팔지 않는다.
LINES = {"Terran Engineering Bay": (7,), "Terran Armory": (8, 9), "Zerg Evolution Chamber": (10, 11),
         "Protoss Forge": (13,)}
# 사거리 연구는 처음부터 되어 있게 한다. 유닛 → (업그레이드, 지상 사거리에 더할 픽셀, 공중 사거리에 더할 픽셀).
# 영웅 드라군과 영웅 골리앗은 연구가 없어도 늘 길다 (OpenBW 의 weapon_max_range).
REACH = {"Terran Marine": (16, 32, 32), "Zerg Hydralisk": (30, 32, 32), "Protoss Dragoon": (33, 64, 64), "Terran Goliath": (54, 0, 96),
         "Fenix (Dragoon)": (None, 64, 64), "Alan Schezar (Goliath)": (None, 0, 96)}
# 유닛 → 처음부터 쓸 수 있게 열어 둘 기술. 여기 없는 기술은 이 놀이에서 쓸 데가 없거나 판을 깨서 닫는다(NOTES.md 의 "버튼").
STIM, SIEGE, BURROW = 0, 5, 11
SKILLS = {"Terran Marine": STIM, "Terran Firebat": STIM, "Jim Raynor (Marine)": STIM, "Gui Montag (Firebat)": STIM,
          "Terran Siege Tank (Tank Mode)": SIEGE, "Edmund Duke (Tank Mode)": SIEGE, "Zerg Lurker": BURROW}
SIEGED = {"Terran Siege Tank (Tank Mode)": "Terran Siege Tank (Siege Mode)", "Edmund Duke (Tank Mode)": "Edmund Duke (Siege Mode)"}
SPARE = ("Rhynadon (Badlands Critter)", "Bengalaas (Jungle Critter)", "Scantid (Desert Critter)",
         "Ragnasaur (Ashworld Critter)", "Ursadon (Ice World Critter)", "Kakaru (Twilight Critter)")
NEVER = {"Zerg Broodling": "저절로 죽습니다", "Spider Mine": "걸어 다니지 않습니다", "Zerg Larva": "걸어 다니지 않습니다",
         "Infested Terran": "부딪쳐 터집니다", "Zerg Scourge": "부딪쳐 터집니다", "Protoss Scarab": "혼자 못 나옵니다",
         "Protoss Interceptor": "혼자 못 나옵니다", "Protoss Arbiter": "둘레의 적을 숨겨 아무도 못 칩니다",
         "Danimoth (Arbiter)": "둘레의 적을 숨겨 아무도 못 칩니다", "Protoss Observer": "늘 숨어 있어 아무도 못 칩니다",
         "Nuclear Missile": "유닛이 아닙니다", "Cargo Ship (Unused)": "게임에서 안 쓰는 유닛입니다",
         "Mercenary Gunship (Unused)": "게임에서 안 쓰는 유닛입니다",
         "Terran Siege Tank (Siege Mode)": "움직이지 못합니다", "Edmund Duke (Siege Mode)": "움직이지 못합니다"}

# 글 칸과 채워지는 값. NOTES.md 의 "글 칸" 표와 같다.
TEXTS = {
    "title": "", "description": "", "team": "", "enemy": "", "board": "", "briefing": "limit rounds luck",
    "start": "limit rounds luck", "goal": "limit rounds luck", "shop_line": "name price kind range air",
    "round": "n rounds ground wave", "round_boss": "n rounds wave boss ore", "last": "limit", "boss_down": "boss ore",
    "warn": "n limit", "poor": "price", "bought": "name price", "closed": "name", "early": "name n", "raised": "name price",
    "line": "building", "ticket": "ticket kills", "ticket_bought": "ticket", "ticket_short": "ticket count",
    "hero": "name count", "cash": "ore", "lucky_hero": "name count", "lucky_cash": "ore",
    "lost_stack": "limit", "lost_end": "", "wait": "", "won": "",
    "tag_price": "name price", "tag_ticket": "name tickets", "prices": "",
    "trade_line": "ticket count list", "trade_item": "name count", "trade_ore": "ore",
}
WORDS = ("small", "medium", "large", "air", "tough", "normal", "concussive", "explosive", "air_yes", "air_no", "wave")
# 선택 항목의 글. 항목 → 칸 → (채워지는 값, 꼭 들어가야 하는 값). NOTES.md 의 "선택 항목" 표와 같다.
OPTION_TEXTS = {"boss_deadline": {"start": ("rounds", "rounds"), "goal": ("rounds", ""), "next": ("n boss clock", "boss clock"),
                                  "now": ("n boss clock", "clock"), "left": ("boss clock", "clock"), "lost": ("boss", "")},
                "items": {"start": ("token max", ""), "goal": ("token", ""), "line": ("token name need what", "name what"),
                          "box": ("token carrier", "carrier"), "got": ("token", ""), "bought": ("token price", ""), "full": ("token max", "max"),
                          "rest": ("token seconds", "seconds"), "short": ("token name need", "need"), "empty": ("token name", ""), "over": ("token caster", "caster")}}
BEND = {"one_side", "bosses", "length"}      # 사용자가 바라면 풀 수 있는 뼈대의 검사
BOX = "options.items.carrier"      # 선택 항목 items 를 켰을 때 상자를 든 적의 역할 이름
NAMES = ("runner", "broker", "small", "big", "pad_shop", "pad_trade", "pad_cash", "pad_vendor", *LINES)


def josa(s: str) -> str:
    """앞 글자의 받침을 보고 '을(를)' 같은 표기를 하나로 고른다."""
    pick = {"을(를)": "을를", "이(가)": "이가", "은(는)": "은는", "과(와)": "과와", "(으)로": ("으로", "로")}

    def fix(m):
        ch, mark = m[1], m[3]
        if "가" <= ch <= "힣":
            tail = (ord(ch) - 0xAC00) % 28
        else:
            tail = {"0": 1, "1": 8, "3": 1, "6": 1, "7": 8, "8": 8}.get(ch, 0)
        return m[1] + m[2] + pick[mark][0 if tail and not (mark == "(으)로" and tail == 8) else 1]
    return re.sub(r"([0-9A-Za-z가-힣])([^0-9A-Za-z가-힣]*?)(" + "|".join(map(re.escape, pick)) + ")", fix, s)


class Design:
    def __init__(self, data: dict, stats: dict):
        self.data = data
        self.land, self.rules, self.texts = data["land"], data["rules"], data["text"]
        self.crew, self.foes, self.rounds = data["crew"], data["foes"], data["rounds"]
        self.deadline = data.get("options", {}).get("boss_deadline")      # 선택 항목. 안 적었으면 None
        if self.deadline:
            self.hurry(self.deadline.get("bosses", {}))
        self.items = data.get("options", {}).get("items")                 # 선택 항목. 규칙은 items.py
        if self.items and "carrier" in self.items:
            c = self.items["carrier"]
            self.foes = {**self.foes, BOX: {k: c[k] for k in ("unit", "hp", "armor") if k in c}}
            self.texts = {**self.texts, "names": {**self.texts["names"], BOX: c["name"]}}
        self.trade, self.vendor = data["trade"], data["vendor"]
        self.shop = {d["id"]: d for d in data["shop"]}
        self.heroes = {d["id"]: d for d in data["heroes"]}
        self.guns = {**self.shop, **self.heroes}
        self.people = len(self.land["arenas"])
        self.by_id = {int(k): dict(v, id=int(k)) for k, v in stats.items()}
        self.stats = {}
        for v in self.by_id.values():
            self.stats.setdefault(v["name"], v)
        self._guns = {}

    # 선택 항목: 기한 있는 보스 -------------------------------------------
    def hurry(self, bosses):
        """기한 있는 보스에 따로 적은 체력·방어력·라운드 길이를 쓴다. 설계에 적힌 원래 값은 고치지 않는다."""
        pick = lambda b, *keys: {k: bosses.get(b, {})[k] for k in keys if k in bosses.get(b, {})}
        self.foes = {k: {**f, **pick(k, "hp", "armor")} if k in bosses else f for k, f in self.foes.items()}
        self.rounds = [{**r, **new} if (new := pick(r.get("boss"), "seconds")) else r for r in self.rounds]

    def due(self):
        """라운드 → 그 라운드 시계가 끝나기 전에 잡아야 하는 보스."""
        bosses = self.deadline["bosses"] if self.deadline else {}
        return {n: r["boss"] for n, r in enumerate(self.rounds, 1) if r.get("boss") in bosses}

    def clock(self, n):
        """n 라운드가 열릴 때 화면 시계에 찍히는 수."""
        return round(self.round(n)["seconds"] / TIMER)

    def option_say(self, item, key, **kw):
        kw = {k: f"{v // 60}:{v % 60:02}" if k == "clock" else v for k, v in kw.items()}
        return self.text(self.data["options"][item]["text"][key], **kw)

    def due_rounds(self):
        return ", ".join(map(str, self.due()))

    # 글 ------------------------------------------------------------
    def text(self, s: str, **kw) -> str:
        """{값}, [이름], <색> 을 채우고 조사를 고른다."""
        s = s.format(**kw)
        for k, v in self.texts["names"].items():
            s = s.replace(f"[{k}]", v)
        for k, v in COLORS.items():                  # 태그의 글자를 앞말로 잘못 보지 않게 색부터 바꾸고 조사를 고른다
            s = s.replace(k, v)
        return josa(s)

    def name(self, key):
        return self.texts["names"][key]

    def cost(self, d):
        """상점 품목의 값. 도중에 바뀌면 '80~110' 으로 적는다."""
        both = sorted({d["price"], d.get("late", d)["price"]})
        return "~".join(map(str, both))

    def tag(self, role):
        """게임에서 유닛을 누르면 보이는 이름. 비콘 위 견본을 눌러 값을 알 수 있게, 사는 것은 값을, 영웅은 드는 교환권을 붙인다."""
        sold = {v["ticket"]: v["price"] for v in self.vendor}
        if role in self.shop:
            return self.say("tag_price", name=self.name(role), price=self.cost(self.shop[role]))
        if role in sold:
            return self.say("tag_price", name=self.name(role), price=sold[role])
        if role in self.heroes:
            kinds = dict.fromkeys(self.name(t["ticket"]) for t in self.trade if t.get("hero") == role)
            return self.say("tag_ticket", name=self.name(role), tickets="·".join(kinds))
        return self.name(role)

    def costs(self):
        """값 목록 글에 채우는 값: 파는 유닛의 id 와 파는 교환권(small, big) → 값."""
        return {**{r: self.cost(d) for r, d in self.shop.items()}, **{v["ticket"]: v["price"] for v in self.vendor}}

    def price_list(self):
        """값 목록. 무엇을 어떻게 묶을지는 설계의 글이 정하고 여기서는 값만 채운다."""
        return self.say("prices", **self.costs())

    def trade_lines(self):
        """교환권마다 무엇으로 바꾸는지 한 줄씩."""
        groups = {}
        for t in self.trade:
            what = self.say("trade_ore", ore=t["ore"]) if "ore" in t else self.say("trade_item", name=self.name(t["hero"]), count=t["count"])
            groups.setdefault((t["ticket"], t.get("need", 1)), []).append(what)
        return [self.say("trade_line", ticket=self.name(k), count=n, list=", ".join(v)) for (k, n), v in groups.items()]

    def say(self, key, **kw):
        s = self.texts[key]
        return self.text("\\r\\n".join(s) if isinstance(s, list) else s, **kw)

    def plain(self, s, **kw):
        """색을 뺀 글. 브리핑에는 색을 넣지 않는다."""
        return re.sub("[\x02-\x07]", "", self.text(s, **kw))

    def common(self):
        return {"limit": self.rules["stack_limit"], "rounds": len(self.rounds), "luck": 100 >> self.rules["luck_switches"]}

    def size_of(self, foe):
        w, st = self.texts["words"], self.stats[self.foes[foe]["unit"]]
        return ((w["tough"] if self.foes[foe].get("armor", 0) >= self.rules["tough_armor"] else "")
                + (w["air"] if st["flyer"] else "") + w[SIZES[st["size"]]])

    def wave(self, n):
        return ", ".join(self.text(self.texts["words"]["wave"], name=self.name(f), size=self.size_of(f))
                         for f in self.rounds[n - 1]["foes"])

    # 수치 -----------------------------------------------------------
    def round(self, n):
        """n 라운드(1부터)의 값. 라운드에 안 적은 것은 rules.round 의 값을 쓴다."""
        return {**self.rules["round"], **self.rounds[n - 1]}

    def ticks(self, n):
        r = self.round(n)
        return round(r["spawn_seconds"] / self.rules["spawn_gap_seconds"])

    def total(self, n):
        """한 사람 앞에 나오는 일반 적의 수."""
        return self.ticks(n) * len(self.land["arena"]["mouths"]) * sum(self.round(n)["foes"].values())

    def price(self, role, n):
        """n 라운드에 사는 값. 안 팔면 None."""
        d = self.shop[role]
        if n > d.get("until", 999):
            return None
        late = d.get("late")
        return late["price"] if late and n >= late["round"] else d["price"]

    def rewards(self):
        """킬 수 → [돈, 교환권...]. rules.kills 의 '몇 킬마다' 를 펼친다."""
        out, top = {}, sum(self.total(n) for n in range(1, len(self.rounds) + 1))
        for k in self.rules["kills"]:
            for n in range(k["every"], min(top, k.get("upto", top)) + 1, k["every"]):
                slot = out.setdefault(n, [0, []])
                slot[0] += k.get("ore", 0)
                slot[1] += [k["ticket"]] if "ticket" in k else []
        return dict(sorted(out.items()))

    def gun(self, role, air=False):
        """맞히는 대상에 쓰는 무기. 시작 단계의 화력(dps)을 지켜 한 발 피해를 거꾸로 셈한다. 탱크는 시즈 모드의 무기다."""
        if (role, air) in self._guns:
            return self._guns[role, air]
        d = self.guns[role]
        base = self.stats[SIEGED.get(d["unit"], d["unit"])]
        src = self.by_id.get(base["subunit1"], base) if base["ground_weapon"] >= 130 else base
        k, out = "air" if air else "ground", None
        if src.get(k + "_weapon", 130) < 130:
            cool = src.get(k + "_cooldown") or src["ground_cooldown"]
            hits = max(1, src[k + "_hits"]) * (src["air_dmg_factor"] if air else src["ground_dmg_factor"])
            now = (d.get("air_dps") or d["dps"] if air else d["dps"]) * cool / FPS / hits
            bonus = max(1, round(now * self.rules["upgrade"]["percent"] / 100))
            out = {"weapon": src[k + "_weapon"], "base": max(0, round(now) - START_LEVEL * bonus), "bonus": bonus,
                   "hits": hits, "cooldown": cool, "range": src[k + "_range"] + REACH.get(d["unit"], (0, 0, 0))[1 + air],
                   "type": src[k + "_dmg_type"], "line": src[k + "_dmg_upgrade"], "splash": src["splash_medium"]}
        self._guns[role, air] = out
        return out

    def weapons(self):
        """고칠 무기 번호 → (피해, 강화 폭). 탱크 모드는 시즈 모드와 초당 피해가 같게 한다."""
        out = {}
        for role, d in self.guns.items():
            for g in (self.gun(role), self.gun(role, True)):
                if g:
                    out[g["weapon"]] = (g["base"], g["bonus"])
            if d["unit"] in SIEGED:
                tank, g = self.by_id[self.stats[d["unit"]]["subunit1"]], self.gun(role)
                part = tank["ground_cooldown"] / g["cooldown"]
                out[tank["ground_weapon"]] = (round(g["base"] * part), max(1, round(g["bonus"] * part)))
        return out

    def building(self, role):
        """이 유닛의 공격력을 올리는 건물."""
        g = self.gun(role) or self.gun(role, True)
        return next((b for b, ups in LINES.items() if g and g["line"] in ups), None)

    def buildings(self):
        """마당에 놓을 강화 건물. 파는 유닛이 쓰는 것만."""
        return [b for b in LINES if b in {self.building(r) for r in self.guns}]

    def upgrades(self):
        """파는 유닛이 실제로 쓰는 공격 업그레이드 번호."""
        return sorted({g["line"] for r in self.guns for a in (0, 1) if (g := self.gun(r, bool(a)))})


# --- 설계 파일의 형식 ------------------------------------------------------
# 칸 | 꼴 | 꼭 | 단위와 뜻. NOTES.md 의 "설계 파일 형식" 표와 같다(테스트가 견준다). [] 는 여러 개, * 는 스스로 짓는 이름이다.
FORMAT = """
bend.* | 글 | - | 뼈대의 검사 가운데 풀 것과 까닭(사용자가 한 말). one_side 한 라운드에 지상만이나 공중만, bosses 보스 수, length 라운드 수와 판 길이
concept.line | 글 | 꼭 | 컨셉 한 문장. 맵에는 안 나온다
concept.choices | 글들 | 꼭 | 플레이어가 계속 하는 고민 2~3개
land.size | 수 둘 | 꼭 | 맵의 가로, 세로 타일. 64·96·128·192·256
land.tileset | 정수 | 꼭 | 타일셋 번호 0~7. 아래 "바닥" 표
land.base | 글 | 꼭 | 맨 처음 온통 까는 지형. 못 걷는 것이 좋다
land.ground | 칠하기 | - | 맵 전체에 칠할 것. 맵 타일
land.arena.size | 수 둘 | 꼭 | 구역 한 칸의 가로, 세로 타일
land.arena.paint | 칠하기 | 꼭 | 구역 안 지형. 구역 타일
land.arena.way | 좌표들 | 꼭 | 적이 도는 길이 꺾이는 곳. 차례로 돌고 끝에서 처음으로 간다
land.arena.mouths | 정수들 | 꼭 | 적이 나오는 곳. way 의 몇 번째인지(0부터)
land.arena.stand | 네모들 | 꼭 | 유닛이 설 자리. land.py --fit 이 채운다. 처음에는 [] 로 둔다
land.arena.in | 네모 | 꼭 | 산 유닛이 나오는 곳. 언덕 위
land.arena.zone | 네모 | 꼭 | 쌓인 적을 세는 곳. 길을 다 덮고 남의 구역과 안 겹친다
land.arena.yard | 좌표들 | 꼭 | 강화 건물의 가운데. 건물 종류 수만큼, 포지가 있으면 파일런 몫 하나 더
land.arena.reveal | 좌표들 | 꼭 | 시야를 밝힐 곳. 한 곳이 둘레 10칸쯤
land.arenas[].at | 수 둘 | 꼭 | 사람마다 구역의 왼쪽 위. 맵 타일. 적은 수가 곧 사람 수(1~7)
land.arenas[].flip | 참거짓 | - | 좌우를 뒤집는다
land.shop.size | 수 둘 | 꼭 | 상점 한 곳의 가로, 세로 타일
land.shop.paint | 칠하기 | 꼭 | 상점 안 지형. 상점 타일
land.shop.pads.shop | 좌표들 | 꼭 | 파는 유닛 비콘. shop 차례대로
land.shop.pads.trade | 좌표들 | 꼭 | 교환 비콘. trade 차례대로
land.shop.pads.vendor | 좌표들 | 꼭 | 교환권 파는 비콘. vendor 차례대로
land.shop.home | 수 둘 | 꼭 | runner 가 서는 곳
land.shop.desk | 수 둘 | 꼭 | broker 가 서는 곳
land.shop.wait_small | 수 둘 | 꼭 | 작은 교환권이 나오는 곳
land.shop.wait_big | 수 둘 | 꼭 | 큰 교환권이 나오는 곳
land.shop.reveal | 좌표들 | 꼭 | 시야를 밝힐 곳
land.shops[].at | 수 둘 | 꼭 | 상점의 왼쪽 위. 맵 타일
land.shops[].flip | 참거짓 | - | 좌우를 뒤집는다
land.shops[].people | 정수들 | 꼭 | 이 상점을 쓰는 사람 번호
land.dress.area | 정수 | 꼭 | 장식이 덮을 타일 수. 0 이면 없음
land.dress.seed | 정수 | 꼭 | 장식 자리를 뽑는 씨앗
crew.runner | 유닛 | 꼭 | 비콘에 올려 유닛을 사는 유닛
crew.broker | 유닛 | 꼭 | 비콘에 올려 교환권을 사는 유닛
crew.small | 유닛 | 꼭 | 작은 교환권
crew.big | 유닛 | 꼭 | 큰 교환권
shop[].id | 글 | 꼭 | 역할 이름. 맵 안에서 하나뿐이어야 한다
shop[].unit | 유닛 | 꼭 | 유닛 이름
shop[].price | 정수 | 꼭 | 미네랄
shop[].dps | 수 | 꼭 | 시작 때 1초 피해. 한 마리를 칠 때
shop[].air_dps | 수 | - | 공중을 칠 때. 안 적으면 dps 와 같다
shop[].until | 정수 | - | 이 라운드까지만 판다
shop[].late.round | 정수 | - | 이 라운드부터 값이 바뀐다
shop[].late.price | 정수 | - | 바뀐 값
heroes[].id | 글 | 꼭 | 역할 이름
heroes[].unit | 유닛 | 꼭 | 유닛 이름
heroes[].dps | 수 | 꼭 | 시작 때 1초 피해
heroes[].air_dps | 수 | - | 공중을 칠 때
trade[].ticket | 글 | 꼭 | 낼 교환권. small 이나 big
trade[].hero | 글 | - | 받을 영웅의 id. hero 와 ore 가운데 하나만
trade[].count | 정수 | - | 영웅 몇 기. hero 를 적으면 꼭
trade[].ore | 정수 | - | 받을 미네랄
trade[].need | 정수 | - | 교환권 몇 장. 안 적으면 1
trade[].bonus | 정수 | - | 덤. 영웅이면 몇 기(안 적으면 1), 미네랄이면 얼마(꼭)
vendor[].ticket | 글 | 꼭 | 파는 교환권. small 이나 big
vendor[].price | 정수 | 꼭 | 미네랄
rules.stack_limit | 정수 | 꼭 | 내 구역에 이만큼 쌓이면 진다. 마리
rules.warn_at | 정수들 | 꼭 | 경고할 마리 수. 작은 것부터
rules.tough_armor | 정수 | 꼭 | 방어력이 이만큼이면 안내문에 단단하다고 적는다
rules.prep_seconds | 수 | 꼭 | 첫 라운드까지. 30~90초
rules.final_seconds | 수 | 꼭 | 마지막 라운드 뒤 남은 적을 잡을 시간. 초
rules.spawn_gap_seconds | 수 | 꼭 | 적이 나오는 간격. 초. 0.5~1.5
rules.round.spawn_seconds | 수 | 꼭 | 라운드에서 적이 나오는 동안. 초
rules.round.seconds | 수 | 꼭 | 라운드 하나의 길이. 초
rules.round.ore | 정수 | 꼭 | 라운드가 열릴 때 받는 미네랄
rules.start_ore | 정수 | 꼭 | 시작 미네랄
rules.kills[].every | 정수 | 꼭 | 몇 킬마다
rules.kills[].upto | 정수 | - | 이 킬 수까지만
rules.kills[].ore | 정수 | - | 받을 미네랄
rules.kills[].ticket | 글 | - | 받을 교환권. small 이나 big
rules.luck_switches | 정수 | 꼭 | 덤 확률. 1 이면 1/2, 2 면 1/4, 3 이면 1/8
rules.upgrade.ore | 정수 | 꼭 | 강화 한 번의 미네랄. 늘 같다
rules.upgrade.lines | 정수 | 꼭 | 강화할 수 있는 계열 수. 1 이면 처음 뽑은 유닛의 건물만 남고, 계열 수만큼이면 다 남는다
rules.upgrade.percent | 수 | 꼭 | 강화 한 번에 느는 피해. 시작 피해의 %
rules.upgrade.levels | 정수 | 꼭 | 가장 높은 단계. 3단계에서 시작한다
rules.price_rounds | 정수들 | - | 값 목록(text.prices)을 다시 띄울 라운드. 안 적으면 시작할 때만
rules.stim_uses | 정수 | 꼭 | 스팀팩을 몇 번 쓸 수 있는지. 스팀팩이 있는 유닛의 체력이 된다
foes.*.unit | 유닛 | 꼭 | 적의 유닛 이름. 한 유닛은 한 번만
foes.*.hp | 정수 | 꼭 | 체력. 유닛마다 하나라 라운드마다 다르게 못 준다
foes.*.armor | 정수 | - | 방어력 0~255. 안 적으면 0
rounds[].foes.* | 정수 | 꼭 | 적 이름과 한 번에 나올 마리 수. 체력은 여기 못 적는다
rounds[].spawn_seconds | 수 | - | rules.round 대신 쓸 값
rounds[].seconds | 수 | - | rules.round 대신 쓸 값
rounds[].ore | 정수 | - | rules.round 대신 쓸 값
rounds[].boss | 글 | - | 라운드가 열릴 때 한 마리 나올 적
rounds[].boss_ore | 정수 | - | 보스를 잡으면 받는 미네랄. boss 를 적으면 꼭
text.names.* | 글 | 꼭 | 역할과 적, 교환권, 비콘, 강화 건물의 이름
text.words.* | 글 | 꼭 | 크기, 피해 형태처럼 안내문에 끼우는 말
options.boss_deadline.bosses.*.hp | 정수 | - | 기한이 있을 때의 체력. 안 적으면 foes 의 값
options.boss_deadline.bosses.*.armor | 정수 | - | 기한이 있을 때의 방어력 0~255. 안 적으면 foes 의 값
options.boss_deadline.bosses.*.seconds | 수 | - | 이 보스가 나오는 라운드의 길이. 곧 기한이다. 초. 안 적으면 rounds 의 값
options.boss_deadline.warn_at | 정수들 | 꼭 | 보스가 살아 있을 때 알릴 시계의 수. 큰 것부터 1~4개
options.boss_deadline.text.* | 글 | 꼭 | start, goal, next, now, left, lost. "선택 항목" 절의 표
options.items.token.unit | 유닛 | 꼭 | 들고 있는 물건 상자가 되는 유닛. 땅이나 하늘로 스스로 다니는 것
options.items.token.name | 글 | 꼭 | 상자의 이름
options.items.bag | 수 둘 | 꼭 | 얻은 상자가 서 있는 곳. 상점 타일
options.items.max | 정수 | 꼭 | 이만큼 들고 있으면 더 못 산다. 1~6
options.items.rest | 수 | 꼭 | 하나 쓰고 다음까지. 5~120초
options.items.signs.use | 글 | 꼭 | 쓰는 비콘의 이름
options.items.signs.buy | 글 | - | 사는 비콘의 이름. buy 를 적으면 꼭
options.items.buy.pad | 수 둘 | - | runner 를 올려 상자를 사는 비콘. 상점 타일
options.items.buy.price | 정수 | - | 상자 하나의 미네랄
options.items.carrier.unit | 유닛 | - | 상자를 든 적. 다른 역할과 겹치지 않는 유닛
options.items.carrier.name | 글 | - | 그 적의 이름
options.items.carrier.hp | 정수 | - | 가장 튼튼할 때의 체력
options.items.carrier.armor | 정수 | - | 방어력 0~255. 안 적으면 0
options.items.carrier.rounds[].round | 정수 | - | 나오는 라운드. 사람마다 한 마리
options.items.carrier.rounds[].percent | 정수 | - | 그때의 체력. hp 의 1~100%
options.items.kinds[].id | 글 | 꼭 | 물건의 부호
options.items.kinds[].name | 글 | 꼭 | 물건의 이름. 표시에 나온다
options.items.kinds[].what | 글 | 꼭 | 무엇을 하는지 한 줄. 임무 목표에 나온다
options.items.kinds[].used | 글 | 꼭 | 썼을 때 나오는 글
options.items.kinds[].effect | 글 | 꼭 | gather 모으기, weaken 체력 깎기, clear 없애기, storm 스톰
options.items.kinds[].pad | 수 둘 | 꼭 | 상자를 올려 쓰는 비콘. 상점 타일
options.items.kinds[].sign | 유닛 | 꼭 | 비콘 위에 세워 이름을 보일 유닛이나 작은 건물. 맵에서 안 쓰는 것
options.items.kinds[].need | 정수 | - | 드는 상자 수. 안 적으면 1
options.items.kinds[].at | 정수 | - | 효과가 나는 곳. way 의 몇 번째인지(0부터). storm 말고는 꼭
options.items.kinds[].radius | 수 | - | 그 둘레 몇 칸까지. 3~24. weaken, clear 는 꼭
options.items.kinds[].count | 정수 | - | 적 종류마다 없앨 마리 수. 1~60. clear 는 꼭
options.items.kinds[].damage | 정수 | - | 스톰 한 번이 다 맞았을 때의 피해. storm 은 꼭
options.items.kinds[].caster.unit | 유닛 | - | 스톰을 쓸 유닛. storm 은 꼭
options.items.kinds[].caster.name | 글 | - | 그 이름
options.items.kinds[].caster.count | 정수 | - | 몇 기. 한 기가 스톰을 두 번 쓴다
options.items.kinds[].caster.seconds | 수 | - | 몇 초 뒤에 사라지는지. 10~60
options.items.text.* | 글 | 꼭 | start, goal, line, box, got, bought, full, rest, short, empty, over. "선택 항목" 절의 표
"""
FORMAT = [tuple(s.strip() for s in line.split("|")) for line in FORMAT.strip().splitlines()]
_num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
_nums = lambda n: lambda v: isinstance(v, list) and len(v) == n and all(map(_num, v))
_many = lambda f: lambda v: isinstance(v, list) and all(map(f, v))
_int = lambda v: isinstance(v, int) and not isinstance(v, bool)
_str = lambda v: isinstance(v, str)
SHAPES = {"글": _str, "유닛": _str, "글들": _many(_str), "수": _num, "정수": _int, "정수들": _many(_int), "참거짓": lambda v: isinstance(v, bool),
          "수 둘": _nums(2), "좌표들": _many(_nums(2)), "네모": _nums(4), "네모들": _many(_nums(4)),
          "칠하기": _many(lambda v: isinstance(v, list) and len(v) == 2 and _str(v[0]) and _many(_nums(4))(v[1]))}
SAMPLE = {"수 둘": "[x, y]", "좌표들": "[[x, y], ...]", "네모": "[왼, 위, 오른, 아래]", "네모들": "[[왼, 위, 오른, 아래], ...]",
          "칠하기": '[["지형", [[왼, 위, 오른, 아래], ...]], ...]', "글들": '["글", ...]', "정수들": "[1, 2, ...]"}


def misfits(data) -> list[str]:
    """빠진 칸, 모르는 칸, 꼴이 다른 값, 겹친 id. 모르는 칸을 말없이 버리면 적은 값이 맵에 안 들어간 줄 모른다."""
    tree = {}
    for key, shape, must, _ in FORMAT:
        at, parts = tree, key.replace("[]", ".[]").split(".")
        for k in parts[:-1]:
            at = at.setdefault(k, {})
        at[parts[-1]] = (shape, must == "꼭")
    for key in TEXTS:                                            # 한 줄 글이거나 여러 줄 글
        tree["text"][key] = (None, key != "line")                # line 은 강화 계열을 다 남기면 뜰 일이 없다
    must = lambda node: node[1] if isinstance(node, tuple) else any(must(v) for v in node.values())
    bad = []

    def walk(v, node, where):
        if isinstance(node, tuple):
            if node[0] and not SHAPES[node[0]](v):
                bad.append(f"{where}: {SAMPLE.get(node[0], node[0])} 꼴로 적어야 합니다")
            elif not node[0] and not (_str(v) or _many(_str)(v)):
                bad.append(f"{where}: 글이나 글 여러 줄이어야 합니다")
        elif "[]" in node:
            if not isinstance(v, list) or not v:
                bad.append(f"{where}: 하나 넘게 늘어놓아야 합니다")
                return
            for i, x in enumerate(v):
                name = x.get("id") if isinstance(x, dict) else None
                walk(x, node["[]"], f"{where}.{name}" if name else f"{where}[{i + 1}번째]")
        elif not isinstance(v, dict):
            bad.append(f"{where}: {{...}} 로 묶어 적어야 합니다")
        elif "*" in node:
            for k, x in v.items():
                walk(x, node["*"], f"{where}.{k}")
        else:
            for k in v:
                if k not in node:
                    bad.append(f"{where + '.' if where else ''}{k}: 모르는 칸이라 적어도 맵에 안 들어갑니다. 쓸 수 있는 칸: {', '.join(node)}")
            for k, sub in node.items():
                if k in v:
                    walk(v[k], sub, f"{where}.{k}" if where else k)
                elif must(sub) and k not in ("concept", "late", "options", "boss_deadline", "items", "bend"):
                    bad.append(f"{where + '.' if where else ''}{k}: 칸이 빠졌습니다")
    walk(data, tree, "")
    if not bad:
        seen = {}
        for part, keys in (("crew", data["crew"]), ("shop", [d["id"] for d in data["shop"]]),
                           ("heroes", [d["id"] for d in data["heroes"]]), ("foes", data["foes"])):
            for k in keys:
                if k in seen:
                    bad.append(f"{part}.{k}: {seen[k]} 에도 같은 이름이 있습니다. 나중 것이 앞의 것을 덮으니 이름을 바꾸세요")
                seen.setdefault(k, part)
        for i, t in enumerate(data["trade"], 1):
            for a, b in (("hero", "count"), ("ore", "bonus")):
                if a in t and b not in t:
                    bad.append(f"trade[{i}번째].{b}: {a} 를 적으면 꼭 적어야 합니다")
        for i, d in enumerate(data["shop"]):
            if "late" in d and set(d["late"]) != {"round", "price"}:
                bad.append(f"shop.{d['id']}.late: round 와 price 를 함께 적어야 합니다")
        if o := data.get("options", {}).get("items"):            # 통째로 빼도 되지만 적으면 다 적어야 하는 묶음
            groups = [("buy", o.get("buy"), ("pad", "price")), ("carrier", o.get("carrier"), ("unit", "name", "hp", "rounds")),
                      ("signs", o["signs"] if "buy" in o else None, ("buy",))]
            groups += [(f"carrier.rounds[{i}번째]", r, ("round", "percent")) for i, r in enumerate(o.get("carrier", {}).get("rounds", []), 1)]
            groups += [(f"kinds.{k['id']}.caster", k.get("caster"), ("unit", "name", "count", "seconds")) for k in o["kinds"]]
            bad += [f"options.items.{name}.{k}: 칸이 빠졌습니다" for name, v, keys in groups if v is not None for k in keys if k not in v]
    return bad


def once(pairs):
    """JSON 은 같은 칸을 두 번 적으면 나중 값만 남긴다. 조용히 바뀌지 않게 멈춘다."""
    out = {}
    for k, v in pairs:
        if k in out:
            raise CliError(refuse([f"'{k}' 을(를) 같은 묶음에 두 번 적었습니다. 나중 값만 남으니 하나를 지우세요"]))
        out[k] = v
    return out


# --- 읽기 --------------------------------------------------------------

def add_options(ap):
    ap.add_argument("--design", metavar="설계.json", help="무엇을 만들지 적은 파일. 꼭 준다")
    ap.add_argument("--options", metavar="조각.json", help="선택 항목. 설계의 options 대신 이 파일의 것을 쓴다. options 칸 하나만 담는다")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛", help="역할의 유닛을 바꾼다. 여러 번 쓸 수 있다")
    ap.add_argument("--set", action="append", default=[], metavar="이름=값",
                    help="설계의 숫자 하나를 바꾼다. 점으로 파고든다 (예: rules.stack_limit=150, foes.boss1.hp=9000)")


def read(path):
    with open(path, encoding="utf-8") as f:
        try:
            return json.load(f, object_pairs_hook=once)
        except json.JSONDecodeError as e:
            raise CliError(f"{path}: JSON 이 아닙니다. {e.lineno}번째 줄 {e.colno}번째 글자를 보세요")


def load(path, units=(), sets=(), options=None) -> Design:
    data = read(path)
    if options:
        piece = read(options)
        if not isinstance(piece, dict) or set(piece) != {"options"}:
            raise CliError(f"{options}: 맨 위에는 options 칸 하나만 적습니다")
        data["options"] = piece["options"]
    if bad := misfits(data):
        raise CliError(refuse(bad))
    cli = scmap.Cli("", None)
    stats = json.loads(cli.run("unit-stats", cli.install, "--json"))
    for item in sets:
        key, _, value = item.partition("=")
        *way, last = key.strip().split(".")
        at = data
        try:
            for k in way:
                at = next(d for d in at if d.get("id") == k) if isinstance(at, list) and not k.isdigit() else \
                    at[int(k)] if isinstance(at, list) else at[k]
            if isinstance(at.get(last), bool) or not isinstance(at.get(last), (int, float)):
                raise KeyError(last)
        except (KeyError, IndexError, StopIteration, AttributeError):
            raise CliError(f"--set {key}: 설계에 그런 숫자가 없습니다")
        if way[:1] == ["foes"] and last in data.get("options", {}).get("boss_deadline", {}).get("bosses", {}).get(way[1], {}):
            raise CliError(f"--set {key}: 기한 있는 보스라 options 의 값을 씁니다. options.boss_deadline.bosses.{way[1]}.{last} 를 바꾸세요")
        at[last] = float(value) if "." in value else int(value)
    names = {v["name"].lower(): v["name"] for v in stats.values()}
    names |= {k: v["name"] for k, v in stats.items()}
    for item in units:
        role, _, unit = (s.strip() for s in item.partition("="))
        if unit.lower() not in names:
            raise CliError(f"모르는 유닛 '{unit}'. `splash-cli unit types` 의 이름이나 번호를 씁니다")
        unit = names[unit.lower()]
        slot = next((d for d in data["shop"] + data["heroes"] if d["id"] == role), None) or data["foes"].get(role)
        if role in data["crew"]:
            data["crew"][role] = unit
        elif slot:
            slot["unit"] = unit
        else:
            raise CliError(f"모르는 역할 '{role}'. 쓸 수 있는 역할: " + ", ".join(
                [*data["crew"], *(d["id"] for d in data["shop"] + data["heroes"]), *data["foes"]]))
    des = Design(data, stats)
    if bad := problems(des):
        raise CliError(refuse(bad))
    return des


def refuse(bad):
    """잘못을 설계의 묶음(land, shop, rounds ...)마다 모아 보여 준다. 한 묶음이 많아도 다른 묶음이 안 가려진다."""
    groups = {}
    for b in dict.fromkeys(bad):
        head = re.match(r"(concept|land|crew|shop|heroes|trade|vendor|rules|foes|rounds|text|options)\b", b)
        groups.setdefault(head[1] if head else "난이도와 땅", []).append(b)
    out = ["이 설계로는 맵을 만들지 않습니다."]
    for name, rows in groups.items():
        out.append(f"[{name}] {len(rows)}가지")
        out += [f"  - {b}" for b in rows[:8]] + [f"  - ... {len(rows) - 8}가지 더"] * (len(rows) > 8)
    return "\n".join(out)


# --- 만들기 전에 거르기 ---------------------------------------------------

def problems(des: Design) -> list[str]:
    """설계만 보고 알 수 있는 잘못. 난이도는 balance.py, 지형은 land.py 가 잰다."""
    bad, rules, land = [], des.rules, des.land
    concept = des.data.get("concept", {})
    if not concept.get("line") or not 2 <= len(concept.get("choices", [])) <= 3:
        bad.append("concept: 컨셉 한 문장(line)과 플레이어가 계속 하는 고민 두세 가지(choices)를 먼저 적으세요")
    if not 1 <= des.people <= 7:
        return bad + ["land.arenas: 사람은 1~7명입니다 (8번은 적입니다)"]

    # 유닛
    pieces = {**des.crew, **{r: d["unit"] for r, d in (*des.guns.items(), *des.foes.items())}}
    if set(des.crew) != {"runner", "broker", "small", "big"}:
        return bad + ["crew: runner(사는 유닛), broker(교환권을 사는 유닛), small·big(교환권) 네 역할이 있어야 합니다"]
    seen = {}
    at = {r: f"{k}.{r}" for k, d in (("crew", des.crew), ("shop", des.shop), ("heroes", des.heroes), ("foes", des.foes)) for r in d} | {BOX: BOX}
    for role, unit in pieces.items():
        st = des.stats.get(unit)
        if st is None:
            return bad + [f"{at[role]}: 모르는 유닛 {unit}"]
        if unit in NEVER:
            bad.append(f"{at[role]}: {unit} 은(는) {NEVER[unit]}")
        elif st["permanent_cloak"]:
            bad.append(f"{at[role]}: {unit} 은(는) 늘 숨어 있어 아무도 못 칩니다")
        elif st["id"] >= 106 or st["speed"] <= 0 or unit in scmap.CRASHING_UNITS or "Turret" in unit or "Critter" in unit:
            bad.append(f"{at[role]}: {unit} 은(는) 스스로 다니는 전투 유닛이 아닙니다")
        if unit in seen:
            bad.append(f"{at[role]}.unit: {at[seen[unit]]} 과(와) 같은 유닛입니다. 이름과 체력이 종류마다 하나라 섞입니다")
        seen[unit] = role
        if not des.texts["names"].get(role):
            bad.append(f"text.names 에 {role} 이(가) 없습니다")
    for role in des.crew:
        if des.stats[des.crew[role]]["flyer"]:
            bad.append(f"{at[role]}: 나는 유닛은 상점 밖으로 나갈 수 있습니다")
    weapons = {}
    for role, d in des.guns.items():
        g, a = des.gun(role), des.gun(role, True)
        if des.stats[d["unit"]]["flyer"]:
            bad.append(f"{at[role]}: 나는 유닛은 남의 구역까지 날아갑니다. 땅에 서는 유닛을 고르세요")
        if not g and not a:
            bad.append(f"{at[role]}: {d['unit']} 은(는) 무기가 없습니다"); continue
        if not des.building(role):
            bad.append(f"{at[role]}: {d['unit']} 의 공격력을 올리는 건물이 없습니다")
        for w in (g, a):
            if w and weapons.setdefault(w["weapon"], role) != role:
                bad.append(f"{at[role]}.unit: {at[weapons[w['weapon']]]} 과(와) 같은 무기를 써서 피해를 따로 줄 수 없습니다")
            if w and w["base"] + 20 * w["bonus"] > 65535:
                bad.append(f"{at[role]}: 한 발 피해가 너무 큽니다 (강화까지 65535 이하)")
    for foe, f in des.foes.items():
        air = des.stats[f["unit"]]["flyer"]
        if not 1 <= f["hp"] <= 8000000 or not 0 <= f.get("armor", 0) <= 255:
            bad.append(f"foes.{foe}: 체력은 1~8000000, 방어력은 0~255 입니다")
        if air and not any(des.gun(r, True) for r in des.shop):
            bad.append(f"foes.{foe}: 나는 적인데 공중을 쏘는 상점 유닛이 없습니다")

    # 라운드와 규칙
    used, last, bend = {}, len(des.rounds), des.data.get("bend", {})
    if set(bend) - BEND:
        bad.append(f"bend: 풀 수 있는 것은 {', '.join(sorted(BEND))} 입니다. 다른 기준은 놀 수 있는지를 재는 것이라 못 풉니다")
    lone = {f for f in des.foes if f != BOX}
    for n in range(1, last + 1):
        r = des.round(n)
        wave = list(r["foes"])
        for foe in wave + [r[k] for k in ("boss",) if k in r]:
            if foe not in des.foes:
                return bad + [f"rounds {n}라운드: 모르는 적 {foe}"]
            lone.discard(foe)
        flying = {des.stats[des.foes[f]["unit"]]["flyer"] for f in wave}
        if len(flying) < 2 and "one_side" not in bend:
            bad.append(f"rounds {n}라운드: 지상 적과 나는 적이 함께 나와야 합니다. 둘 다 막을 궁리를 하는 것이 이 놀이입니다. 사용자가 바라면 bend.one_side 에 까닭을 적으세요")
        if len(wave) > 4:
            bad.append(f"rounds {n}라운드: 한 라운드의 적은 네 종류까지입니다")
        if r["seconds"] - r["spawn_seconds"] > 40 or r["seconds"] < r["spawn_seconds"] + 5:
            bad.append(f"rounds {n}라운드: 다 나온 뒤 쉬는 시간은 5~40초여야 합니다")
        if not 15 <= r["spawn_seconds"] <= 90 or not 40 <= r["seconds"] <= 130:
            bad.append(f"rounds {n}라운드: spawn_seconds 는 15~90초, seconds 는 40~130초입니다 (원본은 90초 나오고 120초)")
        if "boss" in r:
            if r["boss"] in used or any(r["boss"] in x["foes"] for x in des.rounds):
                bad.append(f"rounds {n}라운드: 보스 {r['boss']} 은(는) 한 번만 나와야 잡았는지 알 수 있습니다")
            used[r["boss"]] = n
            if not r.get("boss_ore"):
                bad.append(f"rounds {n}라운드: 보스를 잡은 보상 boss_ore 가 없습니다")
    if lone:
        bad.append("foes: 어느 라운드에도 안 나오는 적이 있습니다: " + ", ".join(sorted(lone)))
    if not (3 <= last <= 60 if "length" in bend else 12 <= last <= 40):
        bad.append(f"rounds: {last}개입니다. 원본처럼 길게 커 가는 맛이 나려면 12~40 라운드가 필요합니다. 사용자가 바라면 bend.length 에 까닭을 적으세요 (그래도 3~60)")
    if "boss" not in des.round(last) and "bosses" not in bend:
        bad.append("마지막 라운드에는 보스가 있어야 합니다. 사용자가 바라면 bend.bosses 에 까닭을 적으세요")
    if len(used) < last // 6 and "bosses" not in bend:
        bad.append(f"보스가 {len(used)}번뿐입니다. 여섯 라운드에 한 번은 나와야 긴장이 오릅니다")
    total = sum(des.round(n)["seconds"] for n in range(1, last + 1)) + rules["prep_seconds"] + rules["final_seconds"]
    if not 20 * 60 <= total <= 60 * 60 and "length" not in bend:
        bad.append(f"한 판이 {total / 60:.0f}분입니다. 20~60분이어야 합니다 (원본은 46분쯤)")
    if not 30 <= rules["prep_seconds"] <= 90:
        bad.append("rules.prep_seconds 는 30~90 입니다. 처음 유닛을 사고 세울 시간입니다")
    limit, warn = rules["stack_limit"], rules["warn_at"]
    if des.people * limit > 1250 or limit < 40:
        bad.append(f"stack_limit {limit}: 40 이상이고, 사람 수를 곱해 1250 이하여야 합니다 (맵 전체 유닛은 1700기까지)")
    if not warn or warn != sorted(warn) or warn[-1] >= limit or warn[0] < limit // 4:
        bad.append("warn_at 은 한도의 4분의 1보다 크고 한도보다 작은 수를 차례로 적습니다")
    if not 1 <= rules["luck_switches"] <= 3:
        bad.append("luck_switches 는 1~3 입니다 (덤 확률 1/2, 1/4, 1/8)")
    up = rules["upgrade"]
    if not 1 <= up["lines"] <= len(des.buildings()):
        bad.append(f"rules.upgrade.lines: 강화할 수 있는 계열 수는 1~{len(des.buildings())} 입니다. 고르는 맛을 살리려면 적게, 자유롭게 섞게 하려면 모두 남깁니다")
    if any(not 1 <= n <= last for n in rules.get("price_rounds", [])):
        bad.append(f"rules.price_rounds: 1~{last} 라운드를 적으세요")
    if not 0 < up["percent"] <= 33 or not START_LEVEL < up["levels"] <= 255:
        bad.append("upgrade: percent 는 1~33, levels 는 4~255 입니다")
    if not any("ticket" in k for k in rules["kills"]):
        bad.append("rules.kills: 킬 수로 교환권을 주는 줄이 있어야 합니다. 이 놀이가 크는 방식입니다")

    # 상점과 교환
    if not 3 <= len(des.shop) <= 8:
        bad.append("shop: 파는 유닛은 3~8 가지입니다")
    if len(des.buildings()) < 2:
        bad.append("shop·heroes: 강화 계열이 하나뿐이라 고를 것이 없습니다. 건물이 다른 유닛을 섞으세요")
    given = {t["hero"] for t in des.trade if "hero" in t}
    for i, t in enumerate(des.trade, 1):
        if t["ticket"] not in ("small", "big") or ("hero" in t) == ("ore" in t):
            bad.append(f"trade {i}번째: ticket 은 small 이나 big 이고, hero 와 ore 가운데 하나만 적습니다")
        elif "hero" in t and t["hero"] not in des.heroes:
            bad.append(f"trade {i}번째: 모르는 영웅 {t['hero']}")
    if set(des.heroes) - given:
        bad.append("heroes: 교환할 수 없는 영웅이 있습니다: " + ", ".join(sorted(set(des.heroes) - given)))
    for kind in ("small", "big"):
        if sum(t["ticket"] == kind for t in des.trade) < 2:
            bad.append(f"trade: {kind} 교환권을 쓸 곳이 둘은 있어야 고를 것이 됩니다")
    for kind, items in (("shop", des.shop), ("trade", des.trade), ("vendor", des.vendor)):
        if len(land["shop"]["pads"][kind]) < len(items):
            bad.append(f"land.shop.pads.{kind}: 자리가 {len(land['shop']['pads'][kind])}곳인데 품목이 {len(items)}개입니다. "
                       "자리를 하나 더 적으세요")
    if len(land["arena"]["yard"]) < len(des.buildings()) + ("Protoss Forge" in des.buildings()):
        bad.append(f"land.arena.yard: 강화 건물 {len(des.buildings())}채(포지가 있으면 파일런까지)를 놓을 자리가 모자랍니다")

    # 구도의 숫자
    if not 4 <= len(land["arena"]["way"]) <= 60 // des.people:
        bad.append(f"land.arena.way: 꺾이는 곳은 4~{60 // des.people}개입니다 (명령 트리거 하나에 다 들어가야 합니다)")
    served = sorted(p for s in land["shops"] for p in s["people"])
    if served != list(range(1, des.people + 1)):
        bad.append("land.shops: 모든 사람이 꼭 한 상점에 들어가야 합니다")
    return bad + bad_deadline(des) + bad_items(des) + bad_texts(des)


def bad_items(des):
    if des.items is None:
        return []
    import items
    return items.faults(des)


def bad_deadline(des):
    """선택 항목 '기한 있는 보스' 의 잘못. 라운드 시계가 곧 기한이라 시계는 하나뿐이다."""
    if des.deadline is None:
        return []
    bad, here, last = [], "options.boss_deadline", len(des.rounds)
    bosses, warn = des.deadline.get("bosses", {}), des.deadline["warn_at"]
    came = {r["boss"]: n for n, r in enumerate(des.rounds, 1) if "boss" in r}
    if not bosses:
        bad.append(f"{here}.bosses: 기한을 줄 보스를 하나는 적어야 합니다. 쓸 수 있는 보스: {', '.join(came)}")
    for b in bosses:
        if b not in came:
            bad.append(f"{here}.bosses.{b}: 라운드의 보스가 아닙니다. 쓸 수 있는 보스: {', '.join(came)}")
        elif came[b] == last:
            bad.append(f"{here}.bosses.{b}: 마지막 라운드의 보스입니다. 마지막에는 원래 남은 적을 다 잡아야 하니 빼세요")
        elif came[b] == 1:
            bad.append(f"{here}.bosses.{b}: 1라운드 보스는 미리 알릴 때가 없습니다. 2라운드부터 됩니다")
    clocks = [des.clock(n) for n in des.due()]
    if not 1 <= len(warn) <= 4 or warn != sorted(set(warn), reverse=True) or warn[-1] < 5 or clocks and warn[0] >= min(clocks):
        bad.append(f"{here}.warn_at: 5보다 크거나 같고 보스 라운드의 시계({min(clocks, default=0)})보다 작은 수를 큰 것부터 1~4개 적습니다")
    return bad


def bad_texts(des):
    """빈 글, 모르는 칸, 빠진 칸, 넣을 수 없는 글자."""
    bad, t = [], des.texts
    need = dict(TEXTS)
    if des.rules["upgrade"]["lines"] >= len(des.buildings()):       # 건물이 안 없어지니 알릴 것도 없다
        need.pop("line")
    for key in need:
        if not t.get(key):
            bad.append(f"text.{key}: 글이 비어 있습니다" + (f". 강화 건물이 {len(des.buildings())}채인데 rules.upgrade.lines 가 {des.rules['upgrade']['lines']} 이라 나머지가 없어집니다."
                                                       " 그때 알릴 글을 쓰거나 lines 를 늘려 모두 남기세요" if key == "line" else ""))
    for key in WORDS:
        if key not in t.get("words", {}):
            bad.append(f"text.words.{key}: 글이 없습니다")
    for key in NAMES:
        if not t.get("names", {}).get(key):
            bad.append(f"text.names.{key}: 이름이 없습니다")
    if bad:
        return bad
    need["prices"] = " ".join(des.costs())                   # {마린의 id} 꼴로 적은 자리에 값이 들어간다
    hidden = [k for k in des.costs() if "{" + k + "}" not in " ".join([t["prices"]] if isinstance(t["prices"], str) else t["prices"])]
    if hidden:
        bad.append(f"text.prices: 값이 안 보이는 품목이 있습니다. {', '.join('{' + k + '}' for k in hidden)} 을(를) 넣으세요. 사기 전에 값을 알아야 합니다")
    for key, allowed in need.items():
        for s in t[key] if isinstance(t[key], list) else [t[key]]:
            for _, name, _, _ in string.Formatter().parse(s):
                if name is not None and name not in allowed.split():
                    bad.append(f"text.{key}: {{{name}}} 은(는) 여기서 못 씁니다. 쓸 수 있는 값: {allowed or '없음'}")
            for name in re.findall(r"\[(\w[\w ]*)\]", s):
                if name not in t["names"]:
                    bad.append(f"text.{key}: [{name}] 이라는 이름이 names 에 없습니다")
    # 지금 무엇을 해야 하는지 알려 주는 글에 빠지면 안 되는 말
    for key, must in (("start", "[runner]"), ("ticket", "{ticket}"), ("warn", "{limit}"), ("lost_stack", "{limit}"),
                      ("poor", "{price}"), ("bought", "{price}"), ("tag_price", "{price}"), ("tag_ticket", "{tickets}"), ("round", "{wave}")):
        s = " ".join(t[key]) if isinstance(t[key], list) else t[key]
        if must not in s:
            bad.append(f"text.{key}: {must} 이(가) 들어가야 무엇을 할지 알 수 있습니다")
    # 임무 목표는 색만 봐도 갈려야 한다
    goal = " ".join(t["goal"]) if isinstance(t["goal"], list) else t["goal"]
    lack = [f"{tag} {why}" for tag, why in (("<y>", "제목(노랑)"), ("<g>", "이기는 조건(초록)"), ("<r>", "지는 조건(빨강)"), ("<w>", "숫자와 이름(흰색)")) if tag not in goal]
    if lack:
        bad.append(f"text.goal: 임무 목표에 색이 모자랍니다. 넣을 것: {', '.join(lack)}. 뒤에는 <d> 로 기본색에 돌아옵니다")
    odd = sorted(set(re.findall(r"<[a-z]>", json.dumps(des.data, ensure_ascii=False))) - set(COLORS))
    if odd:
        bad.append(f"text: 모르는 색 태그 {', '.join(odd)}. 쓸 수 있는 것: {', '.join(COLORS)}")
    for item, keys in OPTION_TEXTS.items():
        if item not in des.data.get("options", {}):
            continue
        texts, here = des.data["options"][item].get("text", {}), f"options.{item}.text"
        bad += [f"{here}.{k}: 모르는 칸이라 적어도 맵에 안 들어갑니다. 쓸 수 있는 칸: {', '.join(keys)}" for k in texts if k not in keys]
        for key, (allowed, must) in keys.items():
            s = texts.get(key)
            if not s:
                bad.append(f"{here}.{key}: 글이 비어 있습니다")
                continue
            names = [name for _, name, _, _ in string.Formatter().parse(s) if name is not None]
            bad += [f"{here}.{key}: {{{x}}} 은(는) 여기서 못 씁니다. 쓸 수 있는 값: {allowed or '없음'}" for x in names if x not in allowed.split()]
            bad += [f"{here}.{key}: {{{x}}} 이(가) 들어가야 무엇을 할지 알 수 있습니다" for x in must.split() if x not in names]
            bad += [f"{here}.{key}: [{x}] 이라는 이름이 names 에 없습니다" for x in re.findall(r"\[(\w[\w ]*)\]", s) if x not in t["names"]]
            if '"' in s:
                bad.append(f"{here}.{key}: 글에 큰따옴표를 쓸 수 없습니다")
    if '"' in json.dumps(t, ensure_ascii=False).replace('\\"', "\0") and "\0" in \
            json.dumps(t, ensure_ascii=False).replace('\\"', "\0"):
        bad.append("text: 글에 큰따옴표를 쓸 수 없습니다")
    return bad
