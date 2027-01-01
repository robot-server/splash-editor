"""대본(JSON)을 읽어 처음부터 끝까지 한 번 공연해 보고, 트리거와 시간표를 낸다. 이야기도 수치도 여기에는 없다.

배운 시리즈의 틀 그대로다. 사람(구경꾼)이 가진 트리거가 글·화면·소리·기다림을 맡고, 그때그때 신호를 올리면 컴퓨터가
가진 트리거가 유닛을 만들고 움직이고 죽인다. 사람이 여럿이어도 유닛은 한 번만 나온다. 기다림은 사람마다 한 줄뿐이라 겹치지 않는다.
"""
from __future__ import annotations

import collections
import math
import re

import ground

FRAME = .042                                  # Fastest 한 프레임(초)
SEP = "\n\n//-----------------------------------------------------------------//\n\n"
ROWS = 18                                     # 배운 시리즈는 빈 줄을 넣어 글이 늘 18줄이 되게 했다. 앞 글이 밀려 올라가 한 번에 하나만 보인다
WIDE, LINES = 62, 4                           # 한 줄의 폭(한글 한 자가 2), 한 번에 띄우는 말의 줄 수
VIEW = (8.5, 4.5, 3.5)                        # 화면 가운데에서 확실히 보이는 거리(타일): 옆, 위, 아래. 아래는 조작판과 글이 가린다
PAGE, CUE, CHASE, HOST, GO = "Young Chrysalis", "Psi Emitter", "Data Disc", "Khaydarin Crystal", "Khalis Crystal"     # 데스 값을 변수로 쓰는 유닛
DARK, EYE = "검은 화면", "따라가는 화면"
COLORS = {"기본": 2, "노랑": 3, "흰색": 4, "회색": 5, "빨강": 6, "초록": 7}
TINTS = ("빨강", "파랑", "청록", "보라", "주황", "갈색", "흰색", "노랑")
# 픽셀/프레임. 설치본 표에 속도가 안 적힌(스크립트로 걷는) 유닛만
PACE = {"Terran Marine": 4, "Jim Raynor (Marine)": 4, "Terran Ghost": 4, "Sarah Kerrigan (Ghost)": 4, "Samir Duran (Ghost)": 4, "Alexei Stukov (Ghost)": 4, "Infested Duran": 4,
        "Terran Firebat": 4, "Gui Montag (Firebat)": 4, "Terran Medic": 4, "Terran Civilian": 4, "Terran Goliath": 4.57, "Alan Schezar (Goliath)": 4.57,
        "Terran Siege Tank (Tank Mode)": 4, "Edmund Duke (Tank Mode)": 4, "Zerg Larva": .5, "Zerg Zergling": 5.49, "Devouring One (Zergling)": 5.49, "Zerg Hydralisk": 3.66,
        "Hunter Killer (Hydralisk)": 3.66, "Zerg Ultralisk": 5.12, "Torrasque (Ultralisk)": 5.12, "Zerg Broodling": 6, "Zerg Defiler": 4, "Unclean One (Defiler)": 4,
        "Infested Terran": 5.82, "Infested Kerrigan (Infested Terran)": 4, "Zerg Lurker": 5.82, "Protoss Zealot": 4, "Fenix (Zealot)": 4, "Protoss Dragoon": 5,
        "Fenix (Dragoon)": 5, "Protoss Reaver": 1.78, "Warbringer (Reaver)": 1.78, "Protoss Dark Templar": 4.92, "Protoss Dark Templar (Hero)": 4.92, "Zeratul (Dark Templar)": 4.92,
        "Rhynadon (Badlands Critter)": 2, "Bengalaas (Jungle Critter)": 2, "Scantid (Desert Critter)": 2, "Ragnasaur (Ashworld Critter)": 2, "Ursadon (Ice World Critter)": 2}

# 칸마다 (꼭 적는가, 무엇인지)
TOP = {"title": (1, "맵 이름(40자 안)"), "description": (1, "맵 설명. 작품 소개 한두 줄. 몇 분짜리, 구경하는 맵 같은 안내는 안 쓴다"), "tone": (1, "어떤 분위기인지 한 줄. 대본을 쓰는 기준이고 맵에는 안 들어간다"),
       "minutes": (1, "몇 분짜리. 실제 길이가 2할 넘게 어긋나면 거절"), "objectives": (1, "포스터처럼 제목, 장르, 출연. 브리핑 옆칸과 게임 안 임무 목표에 나온다"), "briefing": (1, '브리핑에 나오는 작품 소개 {"face": 얼굴로 나올 유닛, "lines": [글…]}. 영화 소개처럼 궁금하게 끊고 결말은 말하지 않는다'),
       "start": (0, '안 적으면 바로 시작한다. 시작 버튼을 달아 달라고 할 때만 {"how": "host", stage, unit, at, button, button_unit, text, seats(강퇴용 건물, 빼도 된다)}. 방장이 비콘을 밟으면 시작한다'),
       "sides": (1, "배우들의 편 1~3개 [{name, color, why}]. 편 하나가 컴퓨터 자리 하나다. 나머지 자리는 모두 구경꾼(7·6·5명)"), "crowd": (1, "구경꾼 세력 이름"),
       "map": (1, "땅: size tileset seed base paint decor props black"), "stages": (1, "무대 {이름: {box, marks}}. marks 는 무대 왼쪽 위에서 잰 자리"),
       "cast": (1, "배역 {이름: {unit, side, name, color, count, hp, armor}}"), "sounds": (1, "소리 별명 {별명: sound\\\\...wav}. 안 쓰면 {}"),
       "own_sounds": (0, "맵에 넣을 내 소리 파일 {별명: 파일 경로.wav}"), "scenes": (1, "장면 목록"), "ending": (1, "끝나는 글 {title, hold}. 그 뒤 모두 승리로 끝난다"),
       "unit_names": (0, "배역이 아닌 유닛(소품, 방장 유닛)의 이름 {유닛: 이름}")}
SCENE = {"id": (1, "장면 이름"), "stage": (1, "무대"), "light": (1, "stage 무대를 다 밝힌다, actors 배우 눈에 보이는 만큼만(밤, 공포)"), "camera": (1, "처음 비출 자리"),
         "follow": (1, "cut 말하는 사람을 번갈아 비춘다, frame 화면 밖에서 말할 때만 옮긴다, still 안 옮긴다"), "cast": (1, "시작할 때 서 있는 배역 {배역: 자리}. 나머지는 사라진다"),
         "steps": (1, "차례로 일어나는 일"), "next": (0, "다음 장면의 id. 안 적으면 목록의 다음 장면")}
STEPS = {"say": ("배역이 말한다", "text grow hold voice off show"), "tell": ("이름 없이 아래에 띄우는 글", "grow hold voice show"), "title": ("검은 화면 가운데에 띄우는 글", "hold how voice"),
         "wait": ("가만히 둔다(초)", ""), "look": ("화면을 자리나 배역으로 옮긴다", ""), "shake": ("화면을 흔든다(번). 폭발이나 호통에만 짧게", ""),
         "move": ("배역을 걷게 한다", "to how wait track"), "warp": ("배역을 순식간에 옮긴다", "to"), "enter": ("배역이 나타난다", "at count"), "leave": ("배역이 조용히 사라진다", ""),
         "kill": ("배역이나 소품이 죽는다", "count"), "burst": ("유닛을 만들자마자 죽여 폭발이나 피를 보인다", "at gap count"), "fight": ("두 편이 싸운다", "at a b win seconds losses"),
         "hp": ("체력을 몇 %로 만든다", "to"), "give": ("배역이 편을 바꾼다(색이 바뀐다)", "side"), "light": ("장면 도중에 불을 켜거나(stage) 끈다(actors)", ""), "sound": ("소리를 낸다", ""), "ping": ("미니맵에 표시한다", "")}


def esc(text: str) -> str:
    out = []
    for c in text:
        out.append("\\r\\n" if c == "\n" else f"\\x{ord(c):02X}" if c < " " else "\\" + c if c in '"\\' else c)
    return "".join(out)


def letters(text: str) -> int:
    """읽을 글자 수. 색과 빈칸, 줄바꿈은 안 센다."""
    return sum(c > " " for c in text)


def wide(line: str) -> int:
    return sum(2 if ord(c) > 255 else 1 for c in line if c >= " ")


def least(n: int) -> float:
    """n 글자를 읽는 데 꼭 있어야 하는 시간(초). 배운 시리즈의 짧은 쪽(20자 2초, 30자 2~3초, 50자 3초)보다 조금 길게 잡았다."""
    return max(1.0, .5 + .075 * n)


def easy(n: int) -> float:
    """안 적은 hold. 20자에 3초로, 배운 시리즈의 가운데 값과 같다."""
    return max(1.5, math.ceil((1 + .1 * n) * 2) / 2)


def frames(ms: int) -> int:
    """Wait 가 실제로 먹는 프레임. 엔진은 42씩 빼다가 42보다 작아진 프레임에 다음으로 간다."""
    return ms // 42 + 1


def paint_lines(text: str, color: int) -> list[str]:
    """줄이 바뀌어도 색이 이어지게 줄마다 색을 적는다."""
    out, now = [], chr(color)
    for line in text.split("\n"):
        out.append((now if not line[:1] or line[0] >= " " else "") + line)
        now = next((c for c in reversed(line) if c in "\2\3\4\5\6\7"), now)
    return out


def below(body: list[str]) -> str:
    return "\n" * max(0, ROWS - len(body)) + "\n".join(body)


def centre(text: str, color: int = 4, gray=False) -> str:
    rows = ["\x13" + x for x in paint_lines(text, color)]
    if gray:
        rows = ["\x13\5" + re.sub("[\2-\7\x13]", "", x) for x in rows]
    return "\n" * max(0, ROWS - 6 - len(rows)) + "\n".join(rows) + "\n" * 6 + " "


BLANK = "\n" * (ROWS - 1) + " "


class Actor:
    def __init__(self, name, card, side):
        self.name, self.card, self.side, self.unit = name, card, side, card["unit"]
        self.at, self.count, self.path, self.born, self.pace, self.until = None, 0, None, 0.0, 1.0, 0.0


class Show:
    """한 번 공연한다. paths 가 없으면 곧은 길로 어림한다."""

    def __init__(self, d: dict, stats: dict, paths=None):
        self.d, self.stats, self.paths = d, stats, paths
        self.begin = d.get("start", {"how": "now"})
        self.seats = 8 - len(d["sides"])
        self.slot = {s["name"]: self.seats + 1 + i for i, s in enumerate(d["sides"])}
        self.boss = "Player 8"
        self.people = [f"Player {i}" for i in range(1, self.seats + 1)]
        self.bad, self.look, self.ops, self.frame = [], [], [], 0
        self.where = {}                                                     # 로케이션 이름 → (x, y, 너비, 높이) 타일
        self.here, self.side_now, self.prop, self.lit, self.chases, self.extra, self.now_at = {}, {}, {}, set(), [], 0, None
        self.rows, self.texts, self.cams, self.stills, self.used = [], [], [], [], collections.Counter()
        self.view, self.shown, self.busy_talk, self.scene, self.step, self.war = None, False, 0, None, None, None
        for name, s in d["stages"].items():
            x, y, _w, _h = s["box"]
            for m, (a, b) in s["marks"].items():
                self.where[f"{name}/{m}"] = (x + a - 1, y + b - 1, 2, 2)
        bx, by = d["map"]["black"]
        self.where[DARK], self.where[EYE] = (bx - 1, by - 1, 2, 2), (bx - 1, by - 1, 2, 2)
        for name, s in d["stages"].items():
            for i, (x, y) in enumerate(self.lamps(name)):
                self.where[f"{name} 불 {i + 1}"] = (x - 1, y - 1, 2, 2)
        for p in d["map"]["props"]:
            if "id" in p:
                self.prop[p["id"]] = {"unit": p["unit"], "who": self.owner(p), "at": self.spot(p), "left": True}
                x, y = self.spot(p)
                self.where[f"소품 {p['id']}"] = (x - 1.5, y - 1.5, 3, 3)
                if paths and stats[p["unit"]]["flags"] & 1:                  # 부서지기 전까지는 길을 막는다
                    l, t, r, b = stats[p["unit"]]["body"]
                    self.prop[p["id"]]["block"] = paths.close([int(x * 32 - l), int(y * 32 - t), int(x * 32 + r), int(y * 32 + b)])

    # --- 자리와 사람 ---

    def owner(self, p) -> int:
        return 12 if p.get("side", "중립") == "중립" else self.slot[p["side"]]

    def spot(self, p) -> tuple:
        ox, oy = self.d["stages"][p["stage"]]["box"][:2] if p.get("stage") else (0, 0)
        return ox + p["at"][0], oy + p["at"][1]

    def lamps(self, stage) -> list[tuple]:
        """무대를 밝힐 리빌러 자리. 하나가 10칸 둘레를 본다."""
        x, y, w, h = self.d["stages"][stage]["box"]
        nx, ny = max(1, math.ceil(w / 14)), max(1, math.ceil(h / 14))
        return [(x + w * (i + .5) / nx, y + h * (j + .5) / ny) for j in range(ny) for i in range(nx)]

    def mark(self, name) -> str | None:
        """자리 이름을 로케이션 이름으로. 다른 무대는 '무대/자리' 로 적는다."""
        full = name if isinstance(name, str) and "/" in name else f"{self.scene['stage']}/{name}"
        if full not in self.where or " 불 " in full:
            self.fault(f"자리 {name} 이 없습니다. stages.{full.split('/')[0]}.marks 에 적으세요")
            return None
        return full

    def point(self, loc) -> tuple:
        x, y, w, h = self.where[loc]
        return x + w / 2, y + h / 2

    def pos(self, a: Actor) -> tuple:
        if not a.path:
            return a.at
        return ground.along(a.path, (self.now - a.born) / FRAME * a.pace / 32) if self.now < a.until else a.path[-1]

    def moving(self, a):
        return bool(a.path) and self.now < a.until

    @property
    def now(self) -> float:
        return self.frame * FRAME

    def fault(self, text):
        where = f"scenes[{self.scene['id']}]" + (f".steps[{self.step}]" if self.step is not None else "") if self.scene else "scenes"
        line = f"{where}: {text}"
        if line not in self.bad:
            self.bad.append(line)

    def note(self, text):
        line = (f"scenes[{self.scene['id']}]" + (f".steps[{self.step}]" if self.step is not None else "") if self.scene else "scenes") + f": {text}"
        if line not in self.look:
            self.look.append(line)

    # --- 적어 내려가기 ---

    def you(self, *acts):                       # 사람마다 하는 일
        self.ops += [("v", a) for a in acts]

    def cue(self, *acts):                       # 컴퓨터가 한 번만 하는 일
        self.ops += [("s", a) for a in acts]

    def wait(self, sec):
        ms = max(1, round(sec * 1000))
        self.ops.append(("w", ms))
        self.frame += frames(ms)

    def text(self, shown):
        self.you(f'Display Text Message(Always Display, "{esc(shown)}")')
        self.shown = shown != BLANK

    def clear(self):
        if self.shown:
            self.text(BLANK)

    def play(self, alias):
        own = list(self.d.get("own_sounds", {}))
        s = self.d["sounds"].get(alias) or (f"staredit\\wav\\own{own.index(alias) + 1}.wav" if alias in own else None)
        if not s:
            return self.fault(f"소리 {alias} 가 없습니다. sounds 나 own_sounds 에 적으세요")
        self.used[alias] += 1
        self.you(f'Play WAV("{esc(s)}", {self.d.get("_ms", {}).get(alias, 0)})')

    def camera(self, loc):
        """시점이 바뀔 때 한 번만 옮긴다. 그 사이에는 보는 사람이 마음대로 둘러볼 수 있게 화면을 건드리지 않는다."""
        x, y = self.point(loc)
        w, h = self.d["map"]["size"]
        self.view = (min(w - 10, max(10, x)), min(h - 6, max(6, y))) if loc != DARK else None
        if loc != DARK:
            self.last = loc
        if self.now_at is not None and math.dist(self.point(loc), self.now_at) < .1:
            return
        self.now_at = self.point(loc)
        self.you(f'Center View("{loc}")')
        if loc != DARK:
            if self.cams and self.now - self.cams[-1][0] < 1.5:
                self.note("화면을 옮긴 지 1.5초도 안 돼 또 옮깁니다. 한 번에 둘 다 보이는 자리를 비추세요")
            self.cams.append((self.now, self.view))
            self.busy_talk = 0

    def sees(self, p) -> bool:
        return bool(self.view) and abs(p[0] - self.view[0]) <= VIEW[0] and -VIEW[1] <= p[1] - self.view[1] <= VIEW[2]

    def who(self, a: Actor) -> str:
        return f"Player {self.slot[a.side]}"

    def body(self, unit):
        return self.stats[unit]["body"]

    def twins(self, a: Actor):
        """트리거가 a 와 가려 부를 수 없는 것들: 같은 편의 같은 유닛."""
        out = [b.at if not self.moving(b) else None for b in self.here.values() if b is not a and b.unit == a.unit and b.side == a.side]
        return out + [p["at"] for p in self.prop_all() if p["unit"] == a.unit and p["who"] == self.slot[a.side]]

    def prop_all(self):
        named = [p for p in self.prop.values() if p["left"]]
        return named + [{"unit": p["unit"], "who": self.owner(p), "at": self.spot(p)} for p in self.d["map"]["props"] if "id" not in p]

    def reach(self, a: Actor) -> str:
        """a 만 집는 로케이션."""
        twins = self.twins(a)
        if not twins:
            return "Anywhere"
        p = self.pos(a)
        if self.moving(a) or any(t is None or max(abs(t[0] - p[0]), abs(t[1] - p[1])) < 4 for t in twins):
            self.fault(f"{a.name} 와 같은 편의 같은 유닛({a.unit})이 가까이 있거나 움직이는 중이라 따로 부를 수 없습니다. 영웅 유닛으로 바꾸거나, 편을 나누거나, 4칸 넘게 떼어 세우세요")
        self.extra += 1
        name = f"둘레 {self.extra}"
        self.where[name] = (p[0] - 2, p[1] - 2, 4, 4)
        return name

    def actor(self, name) -> Actor | None:
        if name not in self.d["cast"]:
            self.fault(f"배역 {name} 이 cast 에 없습니다")
        elif name not in self.here:
            self.fault(f"{name} 이 무대에 없습니다. 장면의 cast 에 적거나 먼저 enter 로 내보내세요")
        else:
            return self.here[name]
        return None

    def put(self, name, loc, count=None):
        """배역을 세운다."""
        card = self.d["cast"][name]
        a = Actor(name, card, self.side_now.get(name, card["side"]))
        a.at, a.count = self.point(loc), count or card.get("count", 1)
        s = self.stats[a.unit]
        if s["flags"] & 1:
            self.raise_(a, loc)
        elif not s["flyer"] and self.paths:
            l, t, r, b = self.body(a.unit)
            if not self.paths.stands([l, t, r, b], *a.at):
                self.fault(f"{name}({a.unit})의 몸이 {loc} 에 안 들어갑니다. 벽이나 소품에서 떼어 놓으세요")
            elif a.count > 1:
                free = self.paths.room([l, t, r, b])
                x0, y0 = int(a.at[0] * 4), int(a.at[1] * 4)
                cells = sum(free[y][x] for y in range(max(0, y0 - 16), min(self.paths.h, y0 + 17)) for x in range(max(0, x0 - 16), min(self.paths.w, x0 + 17)))
                if cells < a.count * ((l + r + 8) / 8) * ((t + b + 8) / 8):
                    self.fault(f"{name} {a.count}기가 서기에 {loc} 둘레가 좁습니다. 수를 줄이거나 땅을 넓히세요")
        for other in self.here.values():
            if other.name != name and not self.stats[other.unit]["flyer"] and not s["flyer"] and a.count == other.count == 1 and math.dist(self.pos(other), a.at) < .6:
                self.note(f"{name} 과 {other.name} 이 같은 자리에 겹쳐 서서 하나가 옆으로 밀립니다")
        self.here[name] = a
        for n in range(0, a.count, 50):
            self.cue(f'Create Unit("{self.who(a)}", "{a.unit}", {min(50, a.count - n)}, "{loc}")')
        if sum(x.count for x in self.here.values()) > 400:
            self.fault("무대에 유닛이 400기를 넘습니다. 게임이 더 못 만듭니다")
        return a

    def raise_(self, a, loc):
        """건물을 세운다. 게임처럼 타일에 맞춰 놓고, 서 있는 동안 길을 막는다."""
        s, (x, y) = self.stats[a.unit], a.at
        w, h = s["place_w"], s["place_h"]
        x0, y0 = int(x - w / 2), int(y - h / 2)
        if a.count > 1:
            self.fault(f"{a.name}: 건물은 한 배역에 하나입니다")
        for b in self.here.values():
            p = self.pos(b)
            if not self.stats[b.unit]["flyer"] and x0 - .4 < p[0] < x0 + w + .4 and y0 - .4 < p[1] < y0 + h + .4:
                self.fault(f"{b.name} 이 {loc} 에 서 있어 {a.name} 이 안 지어집니다. 먼저 비켜서게 하세요")
        if self.paths:
            if not all(self.paths.g[j][i] for j in range(y0 * 4, (y0 + h) * 4) for i in range(x0 * 4, (x0 + w) * 4)):
                self.fault(f"{a.name}({a.unit}, {w}x{h}칸)을 지을 자리가 {loc} 에 없습니다. 벽이나 다른 건물에서 떼세요")
            l, t, r, b = s["body"]
            cx, cy = (x0 + w / 2) * 32, (y0 + h / 2) * 32
            a.block = self.paths.close([int(cx - l), int(cy - t), int(cx + r), int(cy + b)])

    def gone(self, a):
        if getattr(a, "block", None) and self.paths:
            self.paths.open(a.block)
        del self.here[a.name]

    def drop(self, name):
        a = self.here[name]
        loc = self.reach(a)
        self.cue(f'Remove Unit At Location("{self.who(a)}", "{a.unit}", All, "{loc}")')
        self.gone(a)

    def light(self, stage, only=True):
        if only:
            if self.lit == {stage}:
                return
            if self.lit:
                self.cue(f'Remove Unit("{self.d["crowd"]}", "Map Revealer")')
            self.lit = set()
        if stage and stage not in self.lit:
            self.lit.add(stage)
            self.cue(*[f'Create Unit("{self.d["crowd"]}", "Map Revealer", 1, "{stage} 불 {i + 1}")' for i in range(len(self.lamps(stage)))])

    def route(self, a: Actor, goal, loc):
        """지금 선 데서 goal 까지의 길. 못 가면 잘못으로 적는다."""
        start = self.pos(a)
        if self.stats[a.unit]["flyer"] or not self.paths:
            return [start, goal]
        way = self.paths.walk(self.body(a.unit), start, goal)
        if way is None:
            self.fault(f"{a.name}({a.unit})이 ({start[0]:.0f}, {start[1]:.0f})에서 {loc} 까지 걸어갈 길이 없습니다. 길을 내거나 warp 로 옮기세요")
            return [start, goal]
        return way

    def speed(self, unit):
        return PACE.get(unit, self.stats[unit]["speed"] / 256)

    # --- 글 ---

    def words(self, step, kind, body, head):
        """글 하나(또는 덧붙는 글)를 띄우고 그만큼 기다린다."""
        for name in step.get("show", []):                                   # 지금 말하는 것이 화면에 보이는가
            loc = None if name in self.here or name in self.prop else self.mark(name)
            p = self.pos(self.here[name]) if name in self.here else self.prop[name]["at"] if name in self.prop else self.point(loc) if loc else None
            if p and not self.sees(p):
                dx, dy = (p[0] - self.view[0], p[1] - self.view[1]) if self.view else (99, 99)
                self.fault(f"지금 이야기하는 {name} 이 화면에 안 보입니다(가운데에서 옆 {dx:+.1f}, 세로 {dy:+.1f}칸. 옆 {VIEW[0]}칸, 위 {VIEW[1]}칸, 아래 {VIEW[2]}칸까지 보입니다). camera 나 look 을 그쪽으로 옮기거나 물건을 가까이 놓으세요")
        parts = step.get("grow") or [[step.get("text") if kind == "say" else body, step.get("hold")]]
        full, seen = "", 0
        for i, (piece, hold) in enumerate(parts):
            full += piece
            n = letters(piece)
            last = i == len(parts) - 1
            hold = easy(n) if hold is None else hold
            need = least(n) if last or n > 12 else .3
            if hold < need:
                self.fault(f'"{piece.strip()[:18]}" 을 읽기에 {hold}초는 짧습니다. {math.ceil(need * 10) / 10}초 넘게 두세요')
            if hold > max(8, 3 * easy(n)):
                self.note(f'"{piece.strip()[:18]}" 을 {hold}초나 띄웁니다')
            rows = paint_lines(full, 4)
            if last:
                self.proof(full, LINES)
            shown = below(([head, ""] if head else []) + rows)
            if i == 0 and step.get("voice"):
                self.play(step["voice"])
            self.texts.append((self.now, self.scene["id"], full, hold))
            self.snap(full)
            left = hold
            while left > 4:                                                 # 배운 시리즈처럼 오래 두는 글은 3초마다 다시 띄워 안 사라지게 한다
                self.text(shown)
                self.wait(3)
                left -= 3
            self.text(shown)
            self.wait(left)
            seen += n
        self.busy_talk += 1
        if self.busy_talk == 8:
            self.note("말만 여덟 번 넘게 이어집니다. 사이에 움직임을 넣으면 덜 지루합니다")

    def snap(self, text):
        """이때 화면에 보이는 것을 적어 둔다. 그림으로 뽑아 구도를 볼 때 쓴다."""
        if self.view:
            self.stills.append({"at": self.now, "scene": self.scene["id"], "view": self.view, "text": text, "units": [(a.unit, self.slot[a.side], *self.pos(a), a.count) for a in self.here.values()]})

    def proof(self, text, lines):
        rows = text.split("\n")
        if len(rows) > lines:
            self.fault(f'"{rows[0][:16]}…" 이 {len(rows)}줄입니다. {lines}줄 안으로 나누세요')
        for r in rows:
            if wide(r) > WIDE:
                self.fault(f'"{r.strip()[:16]}…" 한 줄이 {wide(r)}칸입니다. 한글은 2칸으로 세어 {WIDE}칸 안에서 줄을 바꾸세요')
        odd = {c for c in text if c < " " and c not in "\n\2\3\4\5\6\7"}
        if odd:
            self.fault(f"쓰지 않는 글자 코드가 있습니다: {', '.join(f'0x{ord(c):02X}' for c in sorted(odd))}")
        if re.search(r"을\(를\)|이\(가\)|은\(는\)|와\(과\)", text):
            self.fault(f'"{text[:16]}" 에 을(를) 같은 꼴이 있습니다. 알맞은 쪽만 적으세요')
        if not letters(text):
            self.fault("빈 글입니다")

    # --- 한 가지씩 ---

    def do(self, step):
        kinds = [k for k in step if k in STEPS and not any(k in STEPS[o][1].split() for o in step if o in STEPS and o != k)]
        if len(kinds) != 1:
            return self.fault(f"한 줄에는 일을 하나만 적습니다: {', '.join(STEPS)} 가운데 하나 ({', '.join(step)})")
        kind = kinds[0]
        odd = set(step) - {kind} - set(STEPS[kind][1].split())
        if odd:
            return self.fault(f"{kind} 에 없는 칸입니다: {', '.join(sorted(odd))}. 쓸 수 있는 칸: {STEPS[kind][1] or '없음'}")
        getattr(self, "do_" + kind)(step, step[kind])

    def do_say(self, s, name):
        if name not in self.d["cast"]:
            return self.fault(f"배역 {name} 이 cast 에 없습니다")
        if ("text" in s) == ("grow" in s):
            return self.fault("say 에는 text 나 grow 가운데 하나를 적습니다")
        card = self.d["cast"][name]
        if not s.get("off"):
            a = self.actor(name)
            if not a:
                return
            loc = None
            if self.scene["follow"] == "cut" and self.talker != name or self.scene["follow"] != "still" and not self.sees(self.pos(a)):
                loc = self.spotlight(a)
            if loc:
                if self.scene["follow"] == "frame":
                    self.note(f"{name} 이 안 보여 말할 때 화면이 저절로 옮겨 갑니다. camera 를 다 보이는 자리로 바꾸거나 look 을 적으세요")
                self.camera(loc)
            if not self.sees(self.pos(a)):
                self.fault(f"{name} 이 화면 밖에서 말합니다(가운데에서 옆 {VIEW[0]}칸, 위 {VIEW[1]}칸, 아래 {VIEW[2]}칸까지 보입니다). 먼저 look 으로 비추거나, 목소리만 나오는 것이면 off: true 를 적으세요")
            elif abs(self.pos(a)[0] - self.view[0]) > 7:
                self.note(f"{name} 이 화면 가장자리에서 말합니다. 말하는 사람들의 한가운데를 비추세요")
            self.talker = name
        self.words(s, "say", None, chr(COLORS[card.get("color", "노랑")]) + card["name"])

    def spotlight(self, a: Actor) -> str:
        p = self.pos(a)
        for loc in self.where:
            if "/" in loc and " 불 " not in loc and math.dist(self.point(loc), p) < .1:
                return loc
        self.extra += 1
        name = f"둘레 {self.extra}"
        self.where[name] = (p[0] - 1, p[1] - 1, 2, 2)
        return name

    def do_tell(self, s, text):
        if not self.view:
            return self.fault("비추는 무대가 없습니다")
        self.words(s, "tell", text, None)

    def do_title(self, s, text):
        how, n = s.get("how", "plain"), letters(text)
        hold = s.get("hold", easy(n))
        if how not in ("plain", "fade", "slide"):
            return self.fault("title 의 how 는 plain, fade, slide 입니다")
        if hold < least(n):
            self.fault(f'"{text[:18]}" 을 읽기에 {hold}초는 짧습니다. {math.ceil(least(n) * 10) / 10}초 넘게 두세요')
        self.proof(text, 7)
        self.dim = True
        self.camera(DARK)
        if s.get("voice"):
            self.play(s["voice"])
        self.texts.append((self.now, self.scene["id"] if self.scene else "끝", text, hold))
        if how == "fade":
            self.text(centre(text, gray=True))
            self.wait(.25)
        if how == "slide":
            for gap in (60, 30, 12):
                self.text(centre("\n".join(" " * gap + x for x in text.split("\n"))))
                self.wait(.04)
        left = hold
        while left > 4:
            self.text(centre(text))
            self.wait(3)
            left -= 3
        self.text(centre(text))
        self.wait(left)
        if how == "fade":
            self.text(centre(text, gray=True))
            self.wait(.25)
        self.clear()

    def do_wait(self, s, sec):
        if not isinstance(sec, (int, float)) or not 0 < sec <= 30:
            return self.fault("wait 는 0초 넘고 30초 안입니다")
        if sec > 6 and not any(self.moving(a) for a in self.here.values()):
            self.note(f"아무 일 없이 {sec}초를 기다립니다")
        self.wait(sec)

    def do_look(self, s, target):
        if target in self.d["cast"]:
            a = self.actor(target)
            if not a:
                return
            return self.camera(self.spotlight(a))
        loc = self.mark(target)
        if loc:
            stage = loc.split("/")[0]
            if self.mode == "stage":
                self.light(stage, only=False)
            self.camera(loc)

    def do_shake(self, s, n):
        if not isinstance(n, int) or not 2 <= n <= 12:
            return self.fault("shake 는 2~12번입니다. 12번이 1초쯤입니다")
        if not self.view:
            return self.fault("비추는 무대가 없습니다")
        x, y = self.view
        self.extra += 1
        name = f"흔들 {self.extra}"
        self.where[name] = (x - .5, y - 1.5, 2, 2)
        for _ in range(n):
            for loc in (name, self.last):
                self.you(f'Center View("{loc}")')
                self.wait(.001)
        self.busy_talk = 0

    def do_move(self, s, names):
        names = names if isinstance(names, list) else [names]
        to = s.get("to")
        to = to if isinstance(to, list) else [to] * len(names)
        how = s.get("how", "move")
        if len(to) != len(names) or None in to or how not in ("move", "attack", "patrol"):
            return self.fault("move 에는 to(배역 수만큼 또는 하나)와 how(move, attack, patrol)를 적습니다")
        ends, track = [], s.get("track")
        for name, mark in zip(names, to):
            a, loc = self.actor(name), self.mark(mark)
            if not a or not loc:
                return
            speed = self.speed(a.unit)
            if speed < .3:
                return self.fault(f"{name}({a.unit})은 못 움직이는 유닛입니다")
            way, src = self.route(a, self.point(loc), loc), self.reach(a)
            if not (self.sees(way[0]) or not track and self.sees(way[-1])):
                self.fault(f"{name} 이 화면 밖에서 걸어가 화면 밖에 섭니다(화면 가운데에서 옆 {VIEW[0]}칸, 위 {VIEW[1]}칸, 아래 {VIEW[2]}칸까지 보입니다). 먼저 look 으로 갈 데를 비추거나, 걷기 시작하는 데를 비추고 track: true 로 따라가세요")
            self.cue(f'Order("{self.who(a)}", "{a.unit}", "{src}", "{loc}", {how})')
            a.path, a.born, a.pace = way, self.now, speed
            a.until = self.now + ground.length(way) * 32 / speed * FRAME + .3
            a.at = way[-1]
            ends.append(a.until + (.4 if a.count > 1 else 0))
        self.busy_talk = 0
        if track:
            self.follow(self.here[names[0]], max(ends) if s.get("wait", True) else 0)
        elif s.get("wait", True):
            if max(ends) - self.now > 9:
                self.note(f"{', '.join(names)} 이 걷는 {max(ends) - self.now:.0f}초 동안 아무 일이 없습니다. wait: false 로 두고 사이에 말을 넣거나 길을 줄이세요")
            self.wait(max(ends) - self.now)

    def follow(self, a, end):
        """시점이 다른 데로 옮겨 가는 동안만 배우를 따라간다. 멈추기 조금 전에 놓아서 한 자리에 붙잡지 않는다."""
        if self.sees(a.path[-1]):
            self.note(f"{a.name} 은 이미 보이는 데로 걸어가서 track 을 안 씁니다")
            return self.wait(max(.05, end - self.now))
        if self.twins(a):
            self.fault(f"{a.name} 와 같은 유닛이 또 있어 화면이 따라갈 수 없습니다")
        self.chases.append((self.who(a), a.unit))
        self.cue(self.let(CHASE, len(self.chases)))
        self.wait(.001)
        stop = a.until - .3 - 1.5 * 32 / a.pace * FRAME                     # 1.5칸 남았을 때
        while self.now < stop:
            self.you(f'Center View("{EYE}")')
            self.wait(.05)
        self.cue(self.let(CHASE, 0))
        self.last = self.spotlight(a) if self.moving(a) else self.last
        x, y = self.point(self.last)
        w, h = self.d["map"]["size"]
        self.view, self.now_at = (min(w - 10, max(10, x)), min(h - 6, max(6, y))), None
        self.cams.append((self.now, self.view))
        if end > self.now:
            self.wait(end - self.now)

    def do_warp(self, s, name):
        a, loc = self.actor(name), self.mark(s.get("to"))
        if a and loc:
            self.cue(f'Move Unit("{self.who(a)}", "{a.unit}", All, "{self.reach(a)}", "{loc}")')
            if not self.stats[a.unit]["flyer"] and self.paths and not self.paths.stands(self.body(a.unit), *self.point(loc)):
                self.fault(f"{name} 의 몸이 {loc} 에 안 들어갑니다")
            a.at, a.path, self.busy_talk = self.point(loc), None, 0

    def do_enter(self, s, name):
        if name not in self.d["cast"]:
            return self.fault(f"배역 {name} 이 cast 에 없습니다")
        if name in self.here:
            return self.fault(f"{name} 은 이미 무대에 있습니다")
        loc = self.mark(s.get("at"))
        if loc:
            if not self.sees(self.point(loc)):
                self.note(f"{name} 이 화면 밖({loc})에서 나타납니다. 걸어 들어오게 할 것이 아니면 look 으로 비추세요")
            self.put(name, loc, s.get("count"))
            self.busy_talk = 0

    def do_leave(self, s, name):
        if self.actor(name):
            self.drop(name)
            self.busy_talk = 0

    def do_kill(self, s, name):
        self.busy_talk = 0
        if name in self.prop:
            p = self.prop[name]
            if not p["left"]:
                return self.fault(f"소품 {name} 은 이미 없습니다")
            if not self.sees(p["at"]):
                self.fault(f"소품 {name} 이 화면 밖에서 부서집니다. look 으로 비추세요")
            p["left"] = False
            if p.get("block"):
                self.paths.open(p["block"])
            return self.cue(f'Kill Unit At Location("Player {p["who"]}", "{p["unit"]}", 1, "소품 {name}")')
        a = self.actor(name)
        if not a:
            return
        if not self.sees(self.pos(a)):
            self.fault(f"{name} 이 화면 밖에서 죽습니다. look 으로 비추세요")
        n = s.get("count", a.count)
        self.cue(f'Kill Unit At Location("{self.who(a)}", "{a.unit}", {"All" if n >= a.count else n}, "{self.reach(a)}")')
        a.count -= n
        if a.count <= 0:
            self.gone(a)

    def do_burst(self, s, unit):
        marks = s.get("at")
        marks = marks if isinstance(marks, list) else [marks]
        who = f"Player {self.slot[self.d['sides'][-1]['name']]}"
        if unit not in self.stats or not self.stats[unit]["staredit_avail"] & 2:
            return self.fault(f"burst 의 {unit} 은 트리거로 만들 수 없는 유닛입니다")
        if any(a.unit == unit and self.who(a) == who for a in self.here.values()):
            return self.fault(f"burst 의 {unit} 이 무대에 선 배역과 같은 유닛이라 배역까지 죽습니다. 다른 유닛으로 바꾸세요")
        for i, m in enumerate(marks):
            loc = self.mark(m)
            if not loc:
                return
            if not self.sees(self.point(loc)):
                self.fault(f"{loc} 의 burst 가 화면 밖입니다")
            if not self.stats[unit]["flyer"] and self.paths and not self.paths.stands(self.body(unit), *self.point(loc)):
                self.fault(f"burst 의 {unit} 몸이 {loc} 에 안 들어갑니다. 벽이나 건물 위에서는 나는 유닛(Corsair, Carrier)만 터집니다")
            self.cue(f'Create Unit("{who}", "{unit}", {s.get("count", 1)}, "{loc}")', f'Kill Unit("{who}", "{unit}")')
            if i < len(marks) - 1:
                self.wait(s.get("gap", .1))
        self.busy_talk = 0

    def do_fight(self, s, _):
        s = s["fight"]
        if not isinstance(s, dict) or set(s) - {"at", "a", "b", "win", "seconds", "losses"} or {"at", "a", "b", "win", "seconds"} - set(s) or s["win"] not in ("a", "b", "all", "hold"):
            return self.fault('fight 는 {"at": 자리, "a": [배역…], "b": [배역…], "win": a·b(이기는 편), all(모두 쓰러짐), hold(아무도 안 쓰러지고 다음 일 동안 계속 싸움), "seconds": 초, "losses": 이긴 편의 떼에서 죽는 수} 로 적습니다')
        loc, teams = self.mark(s["at"]), {k: [self.actor(n) for n in s[k]] for k in "ab"}
        if not loc or None in teams["a"] + teams["b"]:
            return
        own = {k: {a.side for a in v} for k, v in teams.items()}
        if own["a"] & own["b"] or len(own["a"] | own["b"]) != 2:
            return self.fault("fight 의 a 와 b 는 서로 다른 편 하나씩이어야 합니다")
        if not 3 <= s["seconds"] <= 60:
            self.fault("fight 의 seconds 는 3~60초입니다")
        for a in teams["a"] + teams["b"]:
            if self.twins(a):
                self.fault(f"{a.name} 와 같은 편의 같은 유닛이 또 있어 누가 쓰러질지 가릴 수 없습니다. 영웅 유닛으로 바꾸거나 한 배역(count)으로 묶으세요")
        for a in self.here.values():
            if a not in teams["a"] + teams["b"] and a.side in own["a"] | own["b"] and math.dist(self.pos(a), self.point(loc)) < 11:
                self.note(f"{a.name} 이 싸움에 안 적혀 있는데 가까이 있어 끼어들거나 맞을 수 있습니다")
        win, lose = {"a": (teams["a"], teams["b"]), "b": (teams["b"], teams["a"]), "all": ([], teams["a"] + teams["b"]), "hold": (teams["a"] + teams["b"], [])}[s["win"]]
        if win and not any(self.stats[a.unit]["can_attack"] for a in win):
            self.fault("이기는 편에 때릴 수 있는 유닛이 없습니다")
        self.calm()
        if not self.view or math.dist(self.view, self.point(loc)) > 4:      # 이미 보이는 데서 싸우면 안 옮긴다
            self.camera(loc)
        pa, pb = (f"Player {self.slot[next(iter(own[k]))]}" for k in "ab")
        self.cue(("ally", pa, pb, "Enemy"), ("ally", pb, pa, "Enemy"))
        self.cue(*[f'Set Invincibility("{self.who(a)}", "{a.unit}", "Anywhere", enabled)' for a in win])
        far = 0
        for a in teams["a"] + teams["b"]:
            way = self.route(a, self.point(loc), loc)
            far = max(far, ground.length(way) * 32 / max(.3, self.speed(a.unit)) * FRAME)
            self.cue(f'Order("{self.who(a)}", "{a.unit}", "Anywhere", "{loc}", attack)')
            a.path, a.born, a.pace, a.until, a.at = way, self.now, self.speed(a.unit), self.now + s["seconds"], self.point(loc)
        if far > s["seconds"] * .6:
            self.fault(f"싸우는 {s['seconds']}초 가운데 {far:.0f}초를 걸어갑니다. 더 가까이 세우거나 seconds 를 늘리세요")
        if s["win"] == "hold":
            self.war = (pa, pb, win)
            self.busy_talk = 0
            for a in win:
                a.until = self.now + min(s["seconds"], far)
            return self.wait(s["seconds"])
        dead, losses, crowd = [], s.get("losses", 0), [a for a in win if a.count > 1]
        for a in lose:
            dead += [a] * a.count
        for i in range(losses):
            a = max(crowd, key=lambda x: x.count - sum(y is x for y in dead), default=None)
            if not a or sum(x is a for x in dead) >= a.count:
                self.fault("losses 가 이긴 편에서 떼로 나온 배역(count 2 넘는 것)의 수보다 많습니다. 이름 있는 배역이 죽는 것은 싸운 뒤에 kill 로 적으세요")
                break
            dead.insert(int((i + .5) * len(dead) / losses), a)
        size = max(1, math.ceil(len(dead) / 24))                            # 트리거가 너무 늘지 않게 많으면 몇씩 쓰러뜨린다
        begin, span, groups = max(far, s["seconds"] * .3), s["seconds"] * .95, [dead[i:i + size] for i in range(0, len(dead), size)]
        self.wait(begin)
        for g in groups:
            for a, n in collections.Counter(id(x) for x in g).items():
                x = next(v for v in g if id(v) == a)
                self.cue(f'Kill Unit At Location("{self.who(x)}", "{x.unit}", {n}, "Anywhere")')
            self.wait(max(.05, (span - begin) / len(groups)))
        for a in lose:
            self.cue(f'Kill Unit("{self.who(a)}", "{a.unit}")')
            self.gone(a)
        for a in win:
            a.count -= sum(x is a for x in dead)
            a.path = None
            if a.count <= 0:
                self.gone(a)
        self.cue(*[f'Set Invincibility("{self.who(a)}", "{a.unit}", "Anywhere", disabled)' for a in win], ("ally", pa, pb, "Ally"), ("ally", pb, pa, "Ally"))
        self.wait(max(.1, s["seconds"] * .05))
        self.busy_talk = 0

    def calm(self):
        """hold 로 이어지던 싸움을 멈춘다."""
        if self.war:
            pa, pb, who = self.war
            self.war = None
            self.cue(("ally", pa, pb, "Ally"), ("ally", pb, pa, "Ally"))
            self.cue(*[f'Set Invincibility("{self.who(a)}", "{a.unit}", "Anywhere", disabled)' for a in who if a.name in self.here])

    def do_hp(self, s, name):
        a = self.actor(name)
        if a and isinstance(s.get("to"), int) and 1 <= s["to"] <= 100:
            self.cue(f'Modify Unit Hit Points("{self.who(a)}", "{a.unit}", {s["to"]}, 0, "{self.reach(a)}")')
        elif a:
            self.fault("hp 의 to 는 1~100 입니다")

    def do_give(self, s, name):
        a = self.actor(name)
        if not a:
            return
        if s.get("side") not in self.slot or s["side"] == a.side:
            return self.fault(f"give 의 side 는 지금 편이 아닌 다른 편이어야 합니다: {', '.join(self.slot)}")
        loc, old = self.reach(a), self.who(a)
        a.side = self.side_now[name] = s["side"]
        self.cue(f'Give Units to Player("{old}", "{self.who(a)}", "{a.unit}", All, "{loc}")')
        self.busy_talk = 0

    def do_light(self, s, how):
        if how not in ("stage", "actors"):
            return self.fault("light 는 stage(켠다)나 actors(끈다)입니다")
        self.mode, self.busy_talk = how, 0
        self.light(self.last.split("/")[0] if how == "stage" and "/" in self.last else self.scene["stage"] if how == "stage" else None)

    def do_sound(self, s, alias):
        self.play(alias)

    def do_ping(self, s, mark):
        loc = self.mark(mark)
        if loc:
            self.you(f'Minimap Ping("{loc}")')

    # --- 처음부터 끝까지 ---

    def order(self) -> list[dict]:
        scenes, by, out, now = self.d["scenes"], {s["id"]: s for s in self.d["scenes"]}, [], self.d["scenes"][0]
        if len(by) < len(scenes):
            self.bad.append("scenes: id 가 겹칩니다")
        while now and len(out) <= len(scenes):
            if now in out:
                self.bad.append(f"scenes[{out[-1]['id']}].next: {now['id']} 로 되돌아가 끝나지 않습니다")
                break
            out.append(now)
            i = scenes.index(now)
            if "next" in now and now["next"] not in by:
                self.bad.append(f"scenes[{now['id']}].next: {now['next']} 이라는 장면이 없습니다")
                break
            now = by[now["next"]] if "next" in now else scenes[i + 1] if i + 1 < len(scenes) else None
        lost = [s["id"] for s in scenes if s not in out]
        if lost:
            self.bad.append(f"scenes: 한 번도 안 나오는 장면이 있습니다: {', '.join(lost)}")
        return out

    def run(self):
        d, self.last, self.talker = self.d, DARK, None
        self.camera(DARK)
        self.wait(2)
        for sc in self.order():
            self.scene, self.step, self.talker, self.mode = sc, None, None, sc["light"]
            begin, n_text, n_cam = self.now, len(self.texts), len(self.cams)
            self.ops.append(("c", f"장면 {sc['id']}"))
            self.clear()
            self.calm()
            self.light(sc["stage"] if sc["light"] == "stage" else None)
            want = {}
            for name, at in sc["cast"].items():
                at = at if isinstance(at, dict) else {"at": at}
                loc = self.mark(at["at"])
                if name not in d["cast"]:
                    self.fault(f"배역 {name} 이 cast 에 없습니다")
                elif loc:
                    want[name] = (loc, at.get("count"))
            for name in list(self.here):
                a = self.here[name]
                if name in want and not self.moving(a) and math.dist(a.at, self.point(want[name][0])) < .1 and want[name][1] in (None, a.count):
                    a.path = None
                    del want[name]
                else:
                    self.drop(name)
            cam = self.mark(sc["camera"])
            if cam and "title" in sc["steps"][0]:                           # 검은 화면부터 시작하면 글이 끝난 뒤에 한 번 비춘다
                self.last = cam
            elif cam:
                self.camera(cam)
            for name, (loc, count) in want.items():
                self.put(name, loc, count)
            self.dim = False
            for i, step in enumerate(sc["steps"], 1):
                self.step = i
                if self.dim and "title" not in step:
                    self.dim = False
                    if "look" not in step:
                        self.camera(self.last)
                self.do(step)
            self.step = None
            if self.texts[n_text:] == [] and len(sc["steps"]) < 2:
                self.note("아무 일도 안 일어나는 장면입니다")
            self.rows.append({"id": sc["id"], "stage": sc["stage"], "begin": begin, "end": self.now, "texts": len(self.texts) - n_text, "cuts": len(self.cams) - n_cam, "light": sc["light"]})
        self.scene = None
        self.clear()
        self.calm()
        self.cue(*[f'Remove Unit At Location("{self.who(a)}", "{a.unit}", All, "Anywhere")' for a in self.here.values()])
        begin = self.now
        self.ops.append(("c", "끝"))
        self.do_title(d["ending"], d["ending"]["title"])
        self.rows.append({"id": "끝", "stage": DARK, "begin": begin, "end": self.now, "texts": 1, "cuts": 0, "light": "-"})
        return self

    # --- 트리거 글 ---

    def briefing(self) -> str:
        """작품 소개. 브리핑에서는 같은 색 코드가 다른 색이라 색을 뺀다."""
        b, plain = self.d["briefing"], lambda t: esc(re.sub("[\2-\7]", "", t))
        body = [f'\tShow Portrait("{b["face"]}", 0);']
        for line in b["lines"]:
            ms = int(easy(letters(line)) * 1000) + 1000
            body.append(f'\tText Message("{plain(line)}", {ms});\n\tWait({ms + 300});')
        head = 'Briefing("All players"){\n'
        return SEP.join([f'{head}\tMission Objectives("{plain(self.d["objectives"])}");\n}}', head + "\n".join(body) + "\n}"])

    def deaths(self, unit, how, n, who=None):
        return f'Deaths("{who or self.boss}", "{unit}", {how}, {n})'

    def let(self, unit, n, who=None):
        return f'Set Deaths("{who or self.boss}", "{unit}", Set To, {n})'

    def triggers(self, extra="") -> str:
        d, out = self.d, []

        def add(who, conds, acts, keep=False):
            names = ",".join(f'"{w}"' for w in who)
            acts = [a + ";" for a in acts] + (["Preserve Trigger();"] if keep else [])
            if len(acts) > 64:
                raise ValueError("트리거 하나에 액션이 64개를 넘습니다")
            out.append(f"Trigger({names}){{\nConditions:\n" + "\n".join(f"\t{c};" for c in conds) + "\n\nActions:\n" + "\n".join(f"\t{a}" for a in acts) + "\n}")

        add(self.people, ["Always()"], [f'Run AI Script("+Vi{n - 1}")' for n in self.slot.values()] + [f'Set Mission Objectives("{esc(d["objectives"])}")'])
        for n in self.slot.values():
            if len(self.slot) > 1:
                add([f"Player {n}"], ["Always()"], [f'Set Alliance Status("Player {m}", Ally)' for m in self.slot.values() if m != n])
        first = []
        if self.begin["how"] == "host":
            self.lobby(add)
            first = [self.deaths(GO, "At least", 1)]
        # 사람의 줄거리와 컴퓨터의 신호로 나눈다
        line, cues, now = [], [], None
        for kind, x in self.ops:
            if kind == "s":
                if now is None:
                    now = []
                    cues.append(now)
                    line.append(self.let(CUE, len(cues)))
                now.append(x)
            elif kind == "w":
                line.append(f"Wait({x})")
                now = None
            elif kind == "c":
                line.append(f'Comment("{x}")')
            else:
                line.append(x)
        line.append("Victory()")
        pages = [line[i:i + 62] for i in range(0, len(line), 62)]
        for i, page in enumerate(pages):
            add(self.people, [self.deaths(PAGE, "Exactly", i, "Current Player")] + first, page + ([self.let(PAGE, i + 1, "Current Player")] if i + 1 < len(pages) else []))
            first = []
        for i, acts in enumerate(cues, 1):
            plain = [a for a in acts if isinstance(a, str)]
            for j in range(0, len(plain), 62):
                add([self.boss], [self.deaths(CUE, "At least", i)], plain[j:j + 62])
            by = collections.defaultdict(list)
            for a in acts:
                if not isinstance(a, str):
                    by[a[1]].append(f'Set Alliance Status("{a[2]}", {a[3]})')
            for who, rows in by.items():
                add([who], [self.deaths(CUE, "At least", i)], rows)
        for i, (who, unit) in enumerate(self.chases, 1):
            add([self.boss], [self.deaths(CHASE, "Exactly", i)], [f'Move Location("{who}", "{unit}", "Anywhere", "{EYE}")'], keep=True)
        self.size = {"장면": len(self.rows) - 1, "신호": len(cues), "쪽": len(pages)}
        return SEP.join(out) + (SEP + extra.strip() if extra.strip() else "")

    def lobby(self, add):
        """방장 방. 후기 편처럼 방장이 시작 비콘을 밟고, 내보낼 사람은 그 사람의 건물을 부순다. 방장이 없거나 나가면 저절로 시작한다."""
        s, crowd = self.begin, self.d["crowd"]
        at, button = f"{s['stage']}/{s['at']}", f"{s['stage']}/{s['button']}"
        lamps = [f'Create Unit("{crowd}", "Map Revealer", 1, "{s["stage"]} 불 {i + 1}")' for i in range(len(self.lamps(s["stage"])))]
        add([self.boss], ["Always()"], lamps)
        add(self.people, ["Always()"], [f'Center View("{at}")', f'Display Text Message(Always Display, "{esc(below(paint_lines(s["text"], 4)))}")'])
        add(self.people, [self.deaths(HOST, "Exactly", 0)], [self.let(HOST, 1), f'Create Unit("Current Player", "{s["unit"]}", 1, "{at}")'])
        if "seats" in s:
            add(self.people, [self.deaths(HOST, "At least", 1), self.deaths(GO, "Exactly", 0), f'Bring("Current Player", "{s["seats"]["unit"]}", "Anywhere", At most, 0)'],
                [f'Display Text Message(Always Display, "{esc(below(paint_lines(s["seats"]["text"], 6)))}")', "Defeat()"])
        done = [self.let(GO, 1), f'Remove Unit("{crowd}", "{s["unit"]}")', f'Remove Unit("{crowd}", "Map Revealer")', f'Remove Unit("Player 12", "{s["button_unit"]}")']
        done += [f'Remove Unit("{crowd}", "{s["seats"]["unit"]}")'] if "seats" in s else []
        add([self.boss], [self.deaths(GO, "Exactly", 0), f'Bring("{crowd}", "{s["unit"]}", "{button}", At least, 1)'], done)
        add([self.boss], [self.deaths(GO, "Exactly", 0), self.deaths(HOST, "At least", 1), f'Command("{crowd}", "{s["unit"]}", At most, 0)'], done)
        for _ in range(2):                                                  # 비콘을 밟자마자 시작하게. 컴퓨터는 달리 기다리는 일이 없다
            add([self.boss], ["Always()"], ["Wait(0)"] * 63, keep=True)
