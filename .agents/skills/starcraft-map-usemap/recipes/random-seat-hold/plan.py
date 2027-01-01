"""설계 파일을 읽고, 지형 없이 알 수 있는 잘못을 모두 찾는다. 맵 만들기와 모의가 함께 쓴다."""
import json
import math
import os
import re

import roles

HERE = os.path.dirname(os.path.realpath(__file__))
FRAMES = 1000 / 42                  # Fastest 1초의 프레임 수
NONE = 130                          # 무기 없음
FIXED = ("picker", "core", "wall")
SIEGE = {5: 30, 23: 25}             # 탱크 → 편 모습
MINE = 13
# 스스로 무기가 없고 속에서 나오는 것이 때리는 유닛 → (그것, 모의에 쓸 사거리·주기·한 번에 때리는 수)
CHILD = {83: (85, 256, 60, 1), 81: (85, 256, 60, 1), 72: (73, 256, 37, 8), 82: (73, 256, 37, 8)}
MERGE = {67: 68, 79: 68, 87: 68, 61: 63, 74: 63}      # 둘이 합쳐 되는 유닛. 단계가 끝날 때 함께 거둔다
GHOSTS = (1, 16, 99, 100, 104)                        # 핵을 쏘는 유닛
UNMEASURED = {**{i: "락다운과 핵" for i in GHOSTS}, 79: "스톰 말고 다른 마법", 87: "스톰 말고 다른 마법", 63: "마법", 46: "마법", 52: "마법", 45: "마법", 49: "마법", 9: "마법", 22: "마법", 60: "디스럽션 웹", 98: "디스럽션 웹",
              71: "마법", 86: "마법", 12: "야마토", 27: "야마토", 28: "야마토", 29: "야마토", 102: "야마토", 72: "인터셉터", 82: "인터셉터", 83: "스캐럽", 81: "스캐럽", 40: "저절로 죽는 것"}
ROOMS = "@"                                            # 상자가 다른 방으로 보내는 것: "@2"
ROOM = 2                            # 처음부터 중립인 유닛 둘레로 비워 두는 타일
PEOPLE = 6                          # 사람 자리. Player 7(지킬 편)과 Player 8(적)을 빼고 남는 것을 모두 쓴다
SIDES = (64, 96, 128, 192, 256)
BEND = {"choice": "단계마다 고를 까닭(아무 세트나, 한 세트만으로도 이겨도 됨)", "copy": "예시와 닮은 것", "difficulty": "난이도가 고른 것과 다른 것", "sight": "처음부터 맵을 다 보여 주는 것", "dodge": "원본에 있는 폭탄 피하기를 빼는 것", "people": "앉을 수 있는 자리를 남기는 것"}
TARGETS = {"easy": (.85, 1), "normal": (.55, 1), "hard": (.2, .92), "brutal": (.03, .65)}     # 설계한 인원이 정답을 쓸 때 이길 확률
LEVELS = {"easy": "쉬움", "normal": "보통", "hard": "어려움", "brutal": "아주 어려움"}
NOTHING = "-"                       # 랜덤 상자의 꽝
COLOR = re.compile(r"\\x([01][0-9a-fA-F])|([\x01-\x08\x0b\x0c\x0e-\x1f])")        # 글 안의 색 코드
COLORS = {2: "기본색", 3: "노랑", 4: "흰색", 6: "빨강", 7: "초록"}
# 색으로 띄워야 하는 글. 나머지(이름, 대기실, 브리핑)에는 색이 없어도 된다
LIT = ("start", "host", "stage", "last", "new_hall", "choose", "box", "box_none", "seat", "seat_last", "ready", "not_ready", "auto", "fight", "leak", "clear", "victory", "defeat", "hold", "core_down", "missed", "dodge_door", "dodge_early", "dodge_go", "dodge_die", "dodge_prize", "dodge_none", "nuke", "moved")
PARTICLES = {"을": ("을", "를"), "를": ("을", "를"), "이": ("이", "가"), "가": ("이", "가"), "은": ("은", "는"), "는": ("은", "는"),
             "으로": ("으로", "로"), "로": ("으로", "로")}
ADDABLE = {"sets", "halls", "stages", "units", "theme", "locations", "place", "triggers", "options"}


class RecipeError(Exception):
    pass


class Faults:
    """잘못을 종류별로 모아 한꺼번에 알린다. 하나가 다른 것을 가리지 않게 한다."""

    def __init__(self, bend=None):
        self.rows, self.notes, self.bend = [], [], bend or {}

    def add(self, kind, where, text, bend=None):
        """못 놀 잘못. bend 를 주면 설계의 같은 이름 칸에 까닭이 있을 때 알리기만 한다."""
        if bend in self.bend:
            self.notes.append((f"풀어 둔 검사 {bend}", where, text))
        else:
            self.rows.append((kind, where, text + (f" 사용자가 일부러 바란 것이면 bend.{bend} 에 까닭을 적으세요" if bend else "")))

    def tell(self, where, text):
        """취향이거나 조용히 정해진 것. 거절하지 않고 알린다."""
        self.notes.append(("알림", where, text))

    def __bool__(self):
        return bool(self.rows)

    def text(self, most=8):
        kinds = list(dict.fromkeys(k for k, _w, _t in self.rows))
        out = []
        for kind in kinds:
            mine = [r for r in self.rows if r[0] == kind]
            out.append(f"[{kind}] {len(mine)}곳")
            out += [f"  - {w}: {t}" for _k, w, t in mine[:most]]
            if len(mine) > most:
                out.append(f"  - 그 밖에 {len(mine) - most}곳")
        return "\n".join(out)

    def told(self):
        return "\n".join(f"{k} - {w}: {t}" for k, w, t in dict.fromkeys(self.notes))

    def stop(self):
        if self.rows:
            raise RecipeError("설계를 고쳐야 합니다.\n" + self.text())


def strict(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise RecipeError(f"같은 칸을 두 번 적었습니다: '{key}'. 하나만 남기세요(나중 값만 남아 앞의 값이 말없이 사라집니다).")
        seen[key] = value
    return seen


def load(path):
    path = path if os.path.isabs(path) else os.path.join(HERE, "data", path)
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f, object_pairs_hook=strict)
    except json.JSONDecodeError as e:
        raise RecipeError(f"{os.path.basename(path)} {e.lineno}번째 줄이 JSON 꼴이 아닙니다: {e.msg}")
    except OSError as e:
        raise RecipeError(f"파일을 열지 못했습니다: {path} ({e.strerror})")


LIMITS, CATALOG, FLOORS, FORMAT = (load(n) for n in ("limits.json", "units.json", "floors.json", "format.json"))
TILESETS = [k for k in FLOORS if not k.startswith("_")]


def with_particle(word, tail):
    """받침을 보고 조사를 고른다."""
    pair, code = PARTICLES[tail], ord(word[-1]) - 0xAC00 if word else -1
    final = code % 28 if 0 <= code < 11172 else 0
    return word + (pair[0] if final and not (pair[0] == "으로" and final == 8) else pair[1])


# --- 꼴 검사 ---

def number(v, whole=False):
    return isinstance(v, int if whole else (int, float)) and not isinstance(v, bool)


def spot(v):
    return isinstance(v, list) and len(v) == 2 and all(number(x) for x in v)


def shape_fault(kind, v, lo, hi):
    """이 값이 그 꼴이 아니면 까닭을 돌려준다."""
    inside = lambda n: (lo is None or n >= lo) and (hi is None or n <= hi)
    size = f"{lo}~{hi}"
    if kind in ("정수", "수"):
        return None if number(v, kind == "정수") and inside(v) else f"{size} 사이의 {kind}여야 합니다 (지금 {v})"
    if kind == "글":
        if not isinstance(v, str) or not v.strip():
            return "글이 비었습니다"
        long = len(plain(v))                                # 색 코드는 화면에 안 보인다
        return None if inside(long) else f"글은 {size}자여야 합니다 (지금 {long}자)"
    if kind == "점":
        return None if spot(v) and (lo is None or all(inside(x) for x in v)) else "[가로, 세로] 꼴이어야 합니다" + (f", 값은 {size}" if lo else "") + f" (지금 {v})"
    if kind == "크기":
        return None if spot(v) and all(x in SIDES for x in v) else f"가로와 세로는 {SIDES} 가운데서 고르세요. 다른 크기는 여는 프로그램에 따라 깨집니다 (지금 {v})"
    if kind == "네모":
        good = isinstance(v, list) and len(v) == 4 and all(number(x) for x in v) and v[0] < v[2] and v[1] < v[3]
        return None if good else f"[왼쪽, 위, 오른쪽, 아래] 꼴이어야 합니다 (지금 {v})"
    if kind == "묶음들" and isinstance(v, list) and v and all(isinstance(x, list) and len(x) == 3 and all(map(number, x)) for x in v) and inside(len(v)):
        return None                                         # [방 번호, x, y] 들
    if kind == "수들":
        return None if isinstance(v, list) and v and all(number(n) and inside(n) for n in v) else f"{size} 사이의 수 목록이어야 합니다"
    if kind in ("점들", "낱말들", "글들", "묶음들"):
        if not isinstance(v, list) or not inside(len(v)):
            return f"{size}개짜리 목록이어야 합니다"
        test = {"점들": spot, "낱말들": lambda x: isinstance(x, str) and x, "글들": lambda x: isinstance(x, str) and x.strip(),
                "묶음들": lambda x: isinstance(x, list) and len(x) in (3, 4) and isinstance(x[0], str) and all(number(n, True) and n > 0 for n in x[1:3])
                and all(number(n, True) and n >= 0 for n in x[3:])}[kind]
        bad = [x for x in v if not test(x)]
        return f"목록 안에 꼴이 다른 것이 있습니다: {bad[0]}" if bad else None
    if kind == "수표":
        good = isinstance(v, dict) and v and all(number(n, True) and inside(n) for n in v.values())
        return None if good else f"{{유닛: 수}} 꼴이어야 하고 수는 {size}입니다"
    if kind == "네모들":
        bad = [x for x in v if shape_fault("네모", x, None, None)] if isinstance(v, list) else None
        return f"{size}개짜리 네모 목록이어야 합니다" if bad is None or not inside(len(v)) else f"[왼쪽, 위, 오른쪽, 아래] 꼴이 아닌 것이 있습니다: {bad[0]}" if bad else None
    if kind == "번호줄들":
        good = isinstance(v, list) and inside(len(v)) and all(isinstance(x, list) and all(number(n, True) for n in x) for x in v)
        return None if good else f"번호 목록 {size}개의 목록이어야 합니다. 예: [[1], [2, 3], []]"
    if kind == "참거짓":
        return None if isinstance(v, bool) else "true 나 false 여야 합니다"
    if kind == "번호들":
        return None if isinstance(v, list) and all(number(n, True) and n > 0 for n in v) else "번호 목록이어야 합니다. 없으면 []"
    if kind == "타일셋":
        return None if v in TILESETS else "타일셋은 " + ", ".join(TILESETS) + " 가운데 하나입니다"
    return None if isinstance(v, str) and v else "비었습니다"


def check_format(design, faults):
    """모르는 칸, 빠진 칸, 꼴이 다른 칸을 찾는다."""
    rows = {tuple(r[0].split(".")): r for r in FORMAT["rows"]}
    exact = {p for p in rows if "*" not in p[-1:]}
    fits = lambda p, path: len(p) == len(path) and all(a in ("*", b) for a, b in zip(p, path))

    def walk(value, path):
        name = ".".join(path)
        row = next((rows[p] for p in sorted(rows, key=lambda p: p[-1] == "*") if fits(p, path)), None)
        if row:
            if path[0] == "theme" and path[-1] not in FORMAT["theme"] and path[-1] not in FORMAT["theme_when"]:
                return faults.add("모르는 칸", name, "쓰이지 않는 칸입니다. 이름을 잘못 적었는지 보고, 아니면 지우세요")
            why = shape_fault(row[1], value, row[2], row[3])
            return faults.add("값", name, why + f". {row[5]}") if why else None
        kids = {p[len(path)] for p in rows if len(p) > len(path) and fits(p[:len(path)], path)}
        if not kids:
            return faults.add("모르는 칸", name, "쓰이지 않는 칸입니다. 이름을 잘못 적었는지 보고, 아니면 지우세요")
        many = kids == {"*"}
        if isinstance(value, dict):
            for key, v in value.items():
                if key.startswith("_"):
                    continue
                walk(v, path + (key,))
        elif isinstance(value, list) and many:
            for i, v in enumerate(value):
                walk(v, path + (str(i + 1),))
        else:
            return faults.add("값", name, "안에 칸이 더 있어야 합니다: " + ", ".join(sorted(kids - {"*"})))
        if not many and isinstance(value, dict):
            for kid in sorted(kids - set(value) - {"*"}):
                p = path + (kid,)
                if p[0] in ("options", "dodge") and len(p) < 2 + (p[0] == "options"):         # 선택 항목은 적은 것만 켜진다
                    continue
                need = [r for q, r in rows.items() if fits(q[:len(p)], p)]
                if any(not r[4] for r in need):
                    faults.add("빠진 칸", ".".join(p), need[0][5] if len(need) == 1 else "안의 칸: " + ", ".join(r[0].split(".")[len(p)] for r in need))
    if not isinstance(design, dict):
        return faults.add("값", "설계", "{ } 로 감싼 목록이어야 합니다")
    walk(design, ())
    try:                                                      # 그 규칙을 켰을 때만 있어야 하는 글
        rules = design["rules"]
        when = {"hold": any("hold" in st for st in design["stages"]), "core_down": rules.get("lose") == "all", "lives": rules["guard"] == "leaks", **needs(design)}
    except (KeyError, TypeError, AttributeError):
        when = {}
    for key, text in {**FORMAT["theme"], **{k: v for k, v in FORMAT["theme_when"].items() if when.get(k)}}.items():
        if isinstance(design.get("theme"), dict) and key not in design["theme"]:
            faults.add("빠진 칸", f"theme.{key}", text)
    return exact


def needs(d):
    """켜진 규칙에 따라 있어야 하는 글."""
    timer, run = d["rules"].get("start", "host") == "timer", "dodge" in d
    ghost = any(d["units"].get(k, {}).get("id") in GHOSTS for s in d["sets"].values() for k in s.get("units", {}))
    return {"missed": not timer, "not_ready": timer, "auto": timer, "nuke": ghost and d["rules"].get("nuke", True), **{k: run for k in ("dodge_door", "dodge_early", "dodge_go", "dodge_die", "dodge_prize")},
            "dodge_none": run and NOTHING in d["dodge"]["prizes"], "box_none": any(x == NOTHING for s in d["sets"].values() for x in s.get("random", [])), "moved": any(str(x).startswith(ROOMS) for s in d["sets"].values() for x in s.get("random", []))}


# --- 설계 ---

def colors(text):
    """글에 쓴 색 번호들."""
    return {int(m[1], 16) if m[1] else ord(m[2]) for m in COLOR.finditer(text)}


def plain(text):
    """색 코드를 뺀 글."""
    return COLOR.sub("", text)


def around_holes(w, h, holes):
    """맵에서 구멍들을 뺀 나머지를 겹치지 않는 네모로 나눈다."""
    ys = sorted({0, h, *(min(max(v, 0), h) for a in holes for v in (a[1], a[3]))})
    done, live = [], {}
    for top, low in zip(ys, ys[1:]):
        x, spans = 0, []
        for a in sorted(a for a in holes if a[1] < low and top < a[3]):
            if a[0] > x:
                spans.append((x, a[0]))
            x = max(x, a[2])
        if x < w:
            spans.append((x, w))
        done += [box for span, box in live.items() if span not in spans]
        live = {s: [s[0], live[s][1] if s in live else top, s[1], low] for s in spans}       # 위 칸과 폭이 같으면 잇는다
    return done + list(live.values())


def along(line):
    """꺾은선의 토막마다 (시작 거리, 길이, 시작점, 방향)."""
    out, at = [], 0
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        size = math.hypot(bx - ax, by - ay) or 1e-6
        out.append((at, size, (ax, ay), ((bx - ax) / size, (by - ay) / size)))
        at += size
    return out


def off_line(line, x, y):
    """꺾은선에서 떨어진 거리."""
    return min(math.hypot(x - ax - t * dx, y - ay - t * dy) for _at, size, (ax, ay), (dx, dy) in along(line) for t in [max(0, min(size, (x - ax) * dx + (y - ay) * dy))])


class Design:
    def __init__(self, path, stats, cast=None, add=()):
        self.path, self.stats, self.faults = os.path.abspath(path), stats, Faults()
        self.data, self.folder = load(self.path), os.path.dirname(self.path)
        self.places, self.extra_units, self.extra_triggers = {}, [], []
        if isinstance(self.data, dict) and isinstance(self.data.get("bend"), dict):
            self.faults.bend = {k: v for k, v in self.data["bend"].items() if k in BEND and isinstance(v, str) and len(v.strip()) >= 4}
        check_format(self.data, self.faults)
        self.faults.stop()
        for name in add:
            self._add(load(os.path.abspath(name)))
        check_format(self.data, self.faults)
        self.faults.stop()
        d = self.data
        self.units, self.sets, self.stages, self.halls, self.rules, self.theme = (d[k] for k in ("units", "sets", "stages", "halls", "rules", "theme"))
        self.place, self.map = d["places"], d["map"]
        self.w, self.h = self.map["size"]
        self.roles, self.mark = roles.Roles(stats), self.place.get("marker", MINE)
        self.tileset = TILESETS.index(self.map["tileset"])
        self.seats, self.n = self.place["seats"], len(self.place["seats"])
        self.lanes, self.cores, r = self.place["lanes"], self.place["cores"], self.rules
        r.setdefault("people", PEOPLE)                          # 안 적으면 앉을 수 있는 만큼 모두
        r.setdefault("party", max(1, r["people"] // 2))
        self.people, self.picks, self.party, self.modes, self.usual = r["people"], r["picks"], r["party"], r["modes"], r["usual"]
        self.full = min(self.n, self.party * self.picks)      # 설계한 인원이 모두 골랐을 때 차는 자리 수
        # 사람 수마다 나오는 적의 비율. waves 는 모두 왔을 때의 수다. 꺼 두면 None
        self.crowd = None if r.get("headcount") is False else r.get("crowd") or [round((c / self.people) ** .7, 2) for c in range(1, self.people + 1)]
        self.leaks, self.lose = r.get("leaks", 0) if r["guard"] == "leaks" else 0, r.get("lose", "any")
        self._check_rules()
        self.faults.stop()
        self.build = self.shop = self.dodge = None
        if d.get("options", {}).get("build"):
            import optional
            self.build = optional.Build(self)
        if d.get("options", {}).get("shop"):
            import optional
            self.shop = optional.Shop(self)
        if "dodge" in d:
            import dodge
            self.dodge = dodge.Dodge(self)
        else:
            self.faults.add("원본", "dodge", "원본에 있는 폭탄 피하기가 없습니다. 칸은 NOTES.md 의 '폭탄 피하기' 에 있습니다.", "dodge")
        for key, unit in (cast or {}).items():
            self._swap(key, unit)
        self._check_nuke()
        self._check_units()
        self.faults.stop()
        self._check_core()
        for job in (self.build, self.shop):
            if job:
                job.check()
        self._check_places()
        self.faults.stop()
        self._check_theme()
        self._check_copy()

    def _add(self, more):
        """골격을 고치지 않고 더 얹는다."""
        wrong = [k for k in more if k not in ADDABLE and not k.startswith("_")]
        if wrong:
            raise RecipeError(f"더할 수 없는 칸입니다: {', '.join(wrong)}. 쓸 수 있는 칸: {', '.join(sorted(ADDABLE))}")
        for key in ("units", "sets", "theme"):
            for name, value in more.get(key, {}).items():
                if name in self.data[key] and key != "theme":
                    raise RecipeError(f"{key}.{name} 은 설계에 이미 있습니다. 다른 이름을 쓰세요.")
                self.data[key][name] = value
        for row in more.get("halls", []):                 # {"hall": 방 번호, "set": 세트, "beacon": 점, "show": 점}
            hall = self.data["halls"][row["hall"] - 1]
            for a, b in (("sets", "set"), ("beacons", "beacon"), ("shows", "show")):
                hall[a].append(row[b])
        for row in more.get("stages", []):
            at = row.get("before", len(self.data["stages"]) + 1)      # 몇 단계 앞에 넣을지. 없으면 맨 뒤
            self.data["stages"].insert(at - 1, {k: v for k, v in row.items() if k != "before"})
        for name, box in more.get("locations", {}).items():
            if shape_fault("네모", box, None, None):
                raise RecipeError(f"locations.{name}: {shape_fault('네모', box, None, None)}")
            self.places[name] = box
        for name, value in more.get("options", {}).items():
            if name in self.data.setdefault("options", {}):
                raise RecipeError(f"options.{name} 은 설계에 이미 있습니다.")
            self.data["options"][name] = value
        self.extra_units += more.get("place", [])         # [유닛 번호, x, y, 플레이어]
        self.extra_triggers += more.get("triggers", [])

    def _swap(self, key, word):
        """유닛을 바꾼다. 초당 피해는 그대로 두고, 사거리가 길어지면 그만큼 약하게 한다."""
        if key not in self.units:
            raise RecipeError(f"units 에 '{key}' 가 없습니다. 바꿀 수 있는 것: {', '.join(self.units)}")
        word, plain = str(word).replace(" ", ""), lambda s: s.replace(" ", "").lower()
        found = [i for i, row in CATALOG["units"].items() if plain(word) == plain(row["name"])] or [i for i, row in self.stats.items() if plain(word) in (i, plain(row["name"]))]
        if not found:
            raise RecipeError(f"--cast {key}={word}: 모르는 유닛입니다. 번호나 영문 이름으로 적거나 --list-units 로 보세요.")
        spec, old = self.units[key], self.body(self.units[key]["id"])
        spec["id"] = int(found[0])
        spec.pop("name", None)
        new = self.body(spec["id"])
        if "hit" in spec and new["ground_weapon"] != NONE:
            rate = lambda b: max(1, b["ground_hits"] * b["ground_dmg_factor"]) / b["ground_cooldown"]
            far = lambda b: 1 + max(0, b["ground_range"] - 32) / 200
            spec["hit"] = max(1, round(spec["hit"] * rate(old) / rate(new) * far(old) / far(new)))
        elif new["ground_weapon"] == NONE:
            spec.pop("hit", None)

    # --- 유닛 ---

    def body(self, unit):
        """무기를 든 몸. 골리앗과 탱크는 포탑이 무기를 든다."""
        s = self.stats[str(unit)]
        if unit in CHILD:
            kid, far, cool, hits = CHILD[unit]
            kid = self.stats[str(kid)]
            return {**kid, "ground_range": far, "air_range": far, "ground_cooldown": cool, "ground_hits": hits, "air_hits": hits}
        return self.stats[str(s["subunit1"])] if s["subunit1"] != 228 else s

    def name(self, key):
        return self.stats[str(self.units[key]["id"])]["name"]

    def row(self, unit):
        """유닛 목록의 줄. 선택 항목의 일꾼과 건물도 여기서 찾는다."""
        more = CATALOG["build"]
        return CATALOG["units"].get(str(unit)) or more["workers"].get(str(unit)) or more["works"].get(str(unit)) or {}

    def label(self, key):
        return self.units[key].get("name") or self.row(self.units[key]["id"]).get("name") or self.name(key)

    def group(self, set_id):
        return self.sets[set_id].get("units", {}) if set_id != NOTHING and not set_id.startswith(ROOMS) else {}

    def outcomes(self, set_id):
        return self.sets[set_id].get("random") or [set_id]

    def _check_units(self):
        f, us, foes = self.faults, set(), set()
        for sid, spec in self.sets.items():
            if ("units" in spec) == ("random" in spec):
                f.add("세트", f"sets.{sid}", "units 와 random 가운데 하나만 적으세요")
            for key in spec.get("units", {}):
                us.add(key)
                if key not in self.units:
                    f.add("세트", f"sets.{sid}.units.{key}", "units 에 없는 이름입니다. units 에 능력치를 적거나 이름을 고치세요")
            for other in spec.get("random", []):
                if other.startswith(ROOMS):
                    if other[1:] not in [str(i) for i in range(1, len(self.halls) + 1)]:
                        f.add("세트", f"sets.{sid}.random", f"'{other}' 에 맞는 방이 없습니다. 방은 {len(self.halls)}개입니다")
                elif other != NOTHING and (other not in self.sets or "random" in self.sets[other]):
                    f.add("세트", f"sets.{sid}.random", f"'{other}' 는 유닛이 적힌 세트가 아닙니다. 꽝은 \"{NOTHING}\" 로 적습니다")
        for i, st in enumerate(self.stages, 1):
            for key, _size, _times, *_lane in st["waves"]:
                foes.add(key)
                if key not in self.units:
                    f.add("단계", f"stages.{i}.waves", f"'{key}' 가 units 에 없습니다")
        for key in FIXED:
            if key not in self.units:
                f.add("유닛", f"units.{key}", {"picker": "비콘에 올릴 유닛", "core": "라이프 건물", "wall": "바리케이드"}[key] + "을 적으세요")
        used, guns = {}, {}
        for key, spec in self.units.items():
            if self.build and key in self.build.added:       # 선택 항목이 따로 본다
                continue
            if self.shop and key in self.shop.sold():
                us.add(key)
            if self.dodge and key == self.dodge.o["runner"]:
                used[spec["id"]], where = key, f"units.{key}"
                for text in self.roles.refuse("runner", spec["id"]):
                    f.add("유닛", where + ".id", f"달리는 유닛으로 쓸 수 없습니다. {text}")
                gun = self.body(spec["id"])["ground_weapon"]
                if gun != NONE:
                    f.add("유닛", where, f"units.{guns[gun]} 와 같은 무기를 씁니다. 다른 유닛으로 바꾸세요") if gun in guns else guns.setdefault(gun, key)
                if "hit" not in spec and gun != NONE:
                    f.add("유닛", where + ".hit", "때리는 유닛이라 피해를 적어야 합니다")
                continue
            where, unit = f"units.{key}", str(spec["id"])
            row = {"name": self.label(key), "side": [], **CATALOG["units"].get(unit, {})}
            want = {"picker": "picker", "core": "core", "wall": "wall"}.get(key)
            side = [want] if want else (["us"] if key in us else []) + (["foe"] if key in foes else [])
            if not side:
                f.add("유닛", where, "세트에도 단계에도 안 나옵니다. 지우거나 쓰세요")
            if len(side) == 2:
                f.add("유닛", where, "막는 쪽과 적이 같은 유닛을 쓰면 능력치를 따로 줄 수 없습니다. 유닛을 나누세요")
            for s in side:
                if s in row["side"]:                     # 재 본 추천
                    continue
                why = self.roles.refuse(s, spec["id"], leaks=self.rules["guard"] == "leaks", shop=bool(self.shop))
                for text in why:
                    f.add("유닛", where + ".id", f"{with_particle(row['name'], '은')} {with_particle(roles.WORDS[s], '으로')} 쓸 수 없습니다. {text}")
                for text in () if why else self.roles.notes(s, spec["id"]):
                    f.tell(where, f"{row['name']}: {text}. 게임에서 확인하세요")
            if "name" not in spec and not CATALOG["units"].get(unit):
                f.tell(where + ".name", f"추천 목록에 없는 유닛이라 이름이 '{row['name']}' 로 나옵니다. 맵에 보일 이름을 적으세요")
            if spec["id"] in used:
                f.add("유닛", where, f"units.{used[spec['id']]} 와 같은 유닛입니다. 능력치는 유닛 종류마다 하나뿐이라 나중 값만 남습니다. 하나로 합치거나 다른 유닛으로 바꾸세요")
            used[spec["id"]] = key
            gun, up = self.body(spec["id"])["ground_weapon"], self.body(spec["id"])["air_weapon"]
            if "siege" in spec and spec["id"] not in SIEGE:
                f.add("유닛", where + ".siege", "시즈탱크에만 적는 칸입니다. 지우세요")
            if "hit_air" in spec and up in (NONE, gun):
                f.add("유닛", where + ".hit_air", "공중을 따로 때리는 무기가 없습니다. 이 칸을 지우세요")
            if "hit_air" not in spec and up not in (NONE, gun) and any(self.flies(k) for st in self.stages for k, *_x in st["waves"]) and key in us:
                f.add("유닛", where + ".hit_air", "공중 적이 나오는 맵입니다. 이 유닛이 공중을 때리는 피해를 적으세요")
            if gun == NONE and "hit" in spec:
                f.add("유닛", where + ".hit", "때리지 않는 유닛입니다. 이 칸을 지우세요")
            if gun != NONE and "hit" not in spec:
                f.add("유닛", where + ".hit", "때리는 유닛이라 피해를 적어야 합니다")
            if gun != NONE and gun in guns:
                f.add("유닛", where, f"units.{guns[gun]} 와 같은 무기를 씁니다. 피해는 무기마다 하나뿐이라 다른 유닛으로 바꾸세요")
            guns[gun] = key
            if "us" in side and spec["id"] in UNMEASURED:
                f.tell(where, f"{row['name']}의 {UNMEASURED[spec['id']]}은 모의가 셈하지 않아 난이도를 다 못 쟀습니다. 잘 쓰면 표보다 쉽습니다")
        if self.build:                                       # 일꾼과 건물도 유닛 종류와 무기를 함께 쓸 수 없다
            self.build.check_units(used, guns)
        why = self.roles.refuse("mark", self.mark) + (["세트나 단계에도 나오는 유닛입니다. 이름과 거두는 때가 섞입니다"] if self.mark in used else [])
        for text in why:
            f.add("자리", "places.marker", f"{with_particle(self.stats[str(self.mark)]['name'], '은')} 표시로 쓸 수 없습니다. {text}")
        for text in () if why else self.roles.notes("mark", self.mark):
            f.tell("places.marker", text)
        if self.dodge:
            for text in self.roles.refuse("bomb", self.dodge.o["bomb"]):
                f.add("폭탄 피하기", "dodge.bomb", text)
        for i, hall in enumerate(self.halls, 1):
            for sid in hall["sets"]:
                if sid not in self.sets:
                    f.add("세트", f"halls.{i}.sets", f"'{sid}' 가 sets 에 없습니다")
            if len(set(hall["sets"])) != len(hall["sets"]):
                f.add("세트", f"halls.{i}.sets", "같은 세트를 두 번 적었습니다")
            if len({s for s in hall["sets"] if self.sets.get(s, {}).get("units")}) < 2:
                f.add("세트", f"halls.{i}.sets", "유닛이 적힌 세트가 둘은 있어야 고를 것이 생깁니다")
            for k in ("beacons", "shows"):
                if len(hall[k]) != len(hall["sets"]):
                    f.add("세트", f"halls.{i}.{k}", f"세트 수({len(hall['sets'])})와 같은 수여야 합니다 (지금 {len(hall[k])})")
        for i, st in enumerate(self.stages, 1):
            if st["hall"] > len(self.halls):
                f.add("단계", f"stages.{i}.hall", f"방은 {len(self.halls)}개뿐입니다")
                continue
            if len(st["answer"]) != self.full:
                f.add("단계", f"stages.{i}.answer", f"설계한 인원이 고르는 수({self.full})만큼 적으세요 (지금 {len(st['answer'])}개)")
            for sid in st["answer"]:
                if sid not in self.halls[st["hall"] - 1]["sets"] or "random" in self.sets.get(sid, {}):
                    f.add("단계", f"stages.{i}.answer", f"'{sid}' 는 {st['hall']}번 방에서 고를 수 있는 세트가 아닙니다(랜덤 상자도 안 됩니다)")

    # --- 단계와 규칙 ---

    def _check_nuke(self):
        """고스트가 있으면 사람마다 핵 사일로를 둔다. 미사일이 인구를 먹어서 서플라이도 함께 놓는다."""
        f, r = self.faults, self.rules
        ghost = any(self.units[k]["id"] in GHOSTS for s in self.sets.values() for k in s.get("units", {}) if k in self.units)
        self.silos = self.place.get("silos", []) if ghost and r.get("nuke", True) else []
        if ghost and r.get("nuke", True):
            if len(self.silos) != self.people:
                f.add("핵", "places.silos", f"고스트가 있는 맵입니다. 사람마다 핵 사일로 자리를 하나씩({self.people}개) 적으세요. 핵 없이 하려면 rules.nuke 를 false 로")
            if "nuke_seconds" not in r:
                f.tell("rules.nuke_seconds", "안 적어서 핵 하나에 20초입니다")
            if self.build:
                f.add("핵", "options.build", "핵의 인구를 대는 서플라이와 짓는 서플라이가 섞입니다. 고스트가 든 세트를 빼거나 rules.nuke 를 false 로 하세요")
        elif self.place.get("silos"):
            f.add("핵", "places.silos", "핵을 쏠 고스트가 없습니다. 지우세요")
        self.nuke_seconds = r.get("nuke_seconds", 20)

    def depots(self):
        """한 사람에게 놓을 서플라이 수. 가진 테란 유닛의 인구에 핵 하나(8)를 더한 만큼이다."""
        need = lambda group: sum(n * self.stats[str(self.units[k]["id"])]["supply"] / 2 for k, n in group.items() if self.units[k]["id"] < 35)
        most = max(need(self.group(s)) for s in self.sets) * (self.picks + bool(self.dodge)) + (sum(need(it["units"]) for it in self.shop.items if "units" in it) if self.shop else 0)
        return math.ceil((most + 8) / 8)

    def flies(self, key):
        return key in self.units and bool(self.stats[str(self.units[key]["id"])]["flyer"])

    def core_hits(self, key):
        """라이프 건물이 이 적을 쏘는가."""
        core = self.body(self.units["core"]["id"])
        return core["air_weapon" if self.flies(key) else "ground_weapon"] != NONE and not self.roles.dark(self.units["core"]["id"])

    def hidden(self):
        """늘 숨어 있는 적이 나오나. 그러면 사람들이 적의 시야를 나눠 받아야 쏠 수 있다."""
        return any(self.stats[str(self.units[w[0]]["id"])]["permanent_cloak"] for st in self.stages for w in st["waves"])

    def shoots_up(self, key):
        return self.body(self.units[key]["id"])["air_weapon"] != NONE

    def beats(self, st, more=1):
        """단계를 차례로 나오는 묶음으로 푼다: [[(유닛, 마릿수, 길 번호)]]. 길 0 은 모든 길에 저마다 그만큼이다.

        order 는 적은 차례대로, mix 는 종류를 번갈아, together 는 모든 줄이 같은 때에 나온다. more 는 난이도의 배수다.
        """
        rows = [[(key, max(1, round(size * more)), lane) for lane in (range(1, len(self.lanes) + 1) if where == [0] else where or [1])] for key, size, _t, *where in st["waves"]]
        times, flow = [row[2] for row in st["waves"]], st["flow"]
        if flow == "order":
            return [row for row, n in zip(rows, times) for _ in range(n)]
        turns = [[row for row, n in zip(rows, times) if t < n] for t in range(max(times))]
        return [sum(turn, []) for turn in turns] if flow == "together" else [row for turn in turns for row in turn]

    def portion(self, heads):
        """이만큼 왔을 때 나오는 적의 비율."""
        return self.crowd[max(1, min(heads, self.people)) - 1] if self.crowd else 1

    def foes(self, st, more=1):
        """유닛 → 마릿수. 시간을 버티는 단계는 그동안 나오는 수를 어림한다."""
        out, beats = {}, self.beats(st, more)
        if "hold" in st:
            beats = [beats[i % len(beats)] for i in range(max(1, int(st["hold"] / st["gap"])))]
        for beat in beats:
            for key, size, _lane in beat:
                out[key] = out.get(key, 0) + size
        return out

    def _check_rules(self):
        f, r = self.faults, self.rules
        for key, reason in self.data.get("bend", {}).items():
            if key not in self.faults.bend:
                f.add("값", f"bend.{key}", f"풀 수 있는 검사는 {', '.join(f'{k}({v})' for k, v in BEND.items())} 이고, 까닭을 4자 넘게 적어야 합니다 (지금 {reason!r})")
        timer = r.get("start", "host") == "timer"
        if r.get("start", "host") not in ("host", "timer"):
            f.add("규칙", "rules.start", "host(방장이 시작 비콘을 밟을 때까지 기다림)나 timer(시간이 되면 시작) 가운데 하나입니다")
        for k in ("prep_first", "prep"):
            if (k in r) != timer:
                f.add("규칙", f"rules.{k}", "start 가 timer 면 준비 시간(초)을 적으세요" if timer else "start 가 host 면 준비 시간이 없습니다. 지우세요")
        if self.people * self.picks > self.n:
            f.add("규칙", "rules.people", f"{self.people}명이 {self.picks}번씩 고르면 자리가 {self.people * self.picks}개 있어야 합니다 (지금 {self.n}개). 자리를 늘리거나 people, picks 를 줄이세요")
        elif self.people * self.picks == self.n:
            f.tell("places.seats", "모두 오면 빈 자리가 하나도 없습니다. 자리를 더 두면 어디가 빌지 모르는 맛이 늘어납니다")
        if self.people < PEOPLE:
            f.add("규칙", "rules.people", f"사람 자리를 {PEOPLE - self.people}개 남깁니다. 이 칸을 지우면 {PEOPLE}명까지 앉습니다.", "people")
        if self.party > self.people:
            f.add("규칙", "rules.party", f"난이도를 맞추는 인원입니다. people({self.people})을 넘을 수 없습니다")
        if r["guard"] not in ("building", "leaks"):
            f.add("규칙", "rules.guard", "building(건물이 부서지면 짐)이나 leaks(정한 수가 지나가면 짐) 가운데 하나입니다")
        elif r["guard"] == "leaks" and "leaks" not in r:
            f.add("규칙", "rules.leaks", "몇 마리까지 지나가도 되는지 적으세요")
        if r["guard"] == "building" and len(self.cores) > 1 and r.get("lose") not in ("any", "all"):
            f.add("규칙", "rules.lose", "지킬 건물이 여럿이면 any(하나라도 부서지면 짐)나 all(다 부서지면 짐)을 적으세요")
        if len(self.cores) == 1 and r.get("lose") == "all":
            f.add("규칙", "rules.lose", "지킬 건물이 하나입니다. 이 칸을 지우세요")
        if not 1 <= self.usual <= len(self.modes):
            f.add("규칙", "rules.usual", f"난이도 번호 1~{len(self.modes)} 가운데 하나입니다. 아무도 안 고르면 이 난이도로 합니다")
        for i, m in enumerate(self.modes, 1):
            if m["target"] not in TARGETS:
                f.add("규칙", f"rules.modes.{i}.target", "얼마나 어렵게 할지입니다. " + ", ".join(f"{k} {v}" for k, v in LEVELS.items()))
            if any(w > len(self.place["walls"]) for w in m["walls"]):
                f.add("규칙", f"rules.modes.{i}.walls", f"바리케이드는 {len(self.place['walls'])}줄뿐입니다")
        for w in range(1, len(self.place["walls"]) + 1):
            if not any(w in m["walls"] for m in self.modes):
                f.add("규칙", f"places.walls.{w}", "어느 난이도에도 안 나옵니다. rules.modes.*.walls 에 번호를 적거나 지우세요")
        if len(self.modes) > 1 and len(self.place["host"].get("modes", [])) != len(self.modes):
            f.add("규칙", "places.host.modes", f"난이도 수({len(self.modes)})만큼 비콘 자리를 적으세요")
        if len(self.modes) > 1 and "lobby" not in r:
            f.add("규칙", "rules.lobby", "난이도를 고르는 시간(초)을 적으세요")
        if r["sight"] not in ("rooms", "seats", "lane", "all"):
            f.add("규칙", "rules.sight", "처음부터 보이는 곳입니다. rooms(고르는 방과 지킬 곳), seats(자리까지), lane(길 전체), all(맵 전체) 가운데 하나입니다")
        elif r["sight"] == "all":
            f.add("규칙", "rules.sight", "맵을 처음부터 다 보여 줍니다. 꼭 다 보여야 하는 놀이일 때만 합니다.", "sight")
        if self.crowd:
            f.tell("rules.headcount", "인원 보정이 켜져 있습니다. 적의 수만 바뀝니다: " + ", ".join(f"{c}명 {k * 100:.0f}%" for c, k in enumerate(self.crowd, 1)))
            if len(self.crowd) != self.people or any(a > b for a, b in zip(self.crowd, self.crowd[1:])) or self.crowd[-1] != 1:
                f.add("규칙", "rules.crowd", f"사람 수({self.people})만큼, 적은 것부터, 마지막은 1 로 적으세요. 예: 0.3, 0.45, 0.6, 0.75, 0.9, 1")
        else:
            f.tell("rules.headcount", "인원 보정이 꺼져 있습니다. 몇 명이 하든 가득 찼을 때의 적이 나옵니다")
            if "crowd" in r:
                f.add("규칙", "rules.crowd", "headcount 가 false 면 쓰이지 않습니다. 지우세요")
        for i, lane in enumerate(self.lanes, 1):
            if not 1 <= lane.get("to", 1) <= len(self.cores):
                f.add("규칙", f"places.lanes.{i}.to", f"지킬 곳 번호 1~{len(self.cores)} 가운데 하나입니다")
            if "to" not in lane and len(self.cores) > 1:
                f.tell(f"places.lanes.{i}.to", "안 적어서 1번 지킬 곳으로 갑니다")
        for i in range(1, len(self.cores) + 1):
            if not any(lane.get("to", 1) == i for lane in self.lanes):
                f.add("규칙", f"places.cores.{i}", "이리로 오는 길이 없습니다")
        for i, seat in enumerate(self.seats, 1):
            if not 1 <= seat.get("lane", 1) <= len(self.lanes):
                f.add("규칙", f"places.seats.{i}.lane", f"길 번호 1~{len(self.lanes)} 가운데 하나입니다")
        for j in range(1, len(self.lanes) + 1):
            if not any(seat.get("lane", 1) == j for seat in self.seats):
                f.add("규칙", f"places.lanes.{j}", "이 길에는 자리가 없습니다. 막을 길이 없는 길은 지우거나 자리를 놓으세요")
        for i, st in enumerate(self.stages, 1):
            if st["flow"] not in ("order", "mix", "together"):
                f.add("규칙", f"stages.{i}.flow", "order(적은 차례대로), mix(종류를 번갈아), together(모든 줄이 같은 때에) 가운데 하나입니다")
            if any(row[3:] and row[3] > len(self.lanes) for row in st["waves"]):
                f.add("규칙", f"stages.{i}.waves", f"길 번호는 1~{len(self.lanes)} 이고 0 은 모든 길입니다")
            if len(self.lanes) > 1 and any(len(row) == 3 for row in st["waves"]):
                f.tell(f"stages.{i}.waves", "길 번호를 안 적은 줄은 1번 길로 갑니다")

    def _check_core(self):
        """엔진 한계와 못 노는 것만 거절하고 취향은 알린다."""
        f, L = self.faults, LIMITS
        worth = []
        for i, st in enumerate(self.stages, 1):
            where, total = f"stages.{i}.waves", sum(self.foes(st, max(m.get("more", 1) for m in self.modes)).values())
            worth.append(sum(n * (self.units[k]["hp"] + self.units[k].get("shields", 0)) for k, n in self.foes(st).items()))
            if total > L["stage_foes"]:
                f.add("엔진 한계", where, f"한 단계에 {total}마리가 나옵니다. {L['stage_foes']}마리를 넘으면 맵에 유닛이 다 안 들어갑니다")
            for beat in self.beats(st, max(m.get("more", 1) for m in self.modes)):
                for lane in range(1, len(self.lanes) + 1):
                    size, g = sum(n for _k, n, j in beat if j == lane), self.lanes[lane - 1]["gate"]
                    if size * 1.6 > (g[2] - g[0]) * (g[3] - g[1]):
                        f.add("좁은 곳", f"places.lanes.{lane}.gate", f"{i}단계에 한 번에 {size}마리가 나오기에 좁습니다. {size * 1.6:.0f}타일 넘게 넓히세요")
                        break
            weak = [k for k in dict.fromkeys(row[0] for row in st["waves"]) if not self.roles.armed(self.units[k]["id"])] if self.rules["guard"] == "building" else []
            stuck = [k for k in weak if not self.core_hits(k)]
            if stuck and "hold" not in st:
                f.add("못 끝남", where, f"{', '.join(map(self.label, stuck))}: 라이프를 못 때리고 라이프도 이것을 못 잡습니다. 새어 나가면 단계가 영영 안 끝납니다. 쏘는 라이프(성큰)로 바꾸거나, rules.guard 를 leaks 로 하거나, 때리는 적으로 바꾸세요")
            if len(weak) == len({row[0] for row in st["waves"]}):
                f.add("질 수 없음", where, "라이프를 때리는 적이 하나도 없어 가만히 있어도 넘어갑니다. 때리는 적을 섞거나 rules.guard 를 leaks 로 하세요")
            if any(self.flies(k) for k, *_x in st["waves"]):
                hall = self.halls[st["hall"] - 1]["sets"]
                if not any(self.shoots_up(k) for s in hall for k in self.group(s)):
                    f.add("못 막음", where, f"공중 적이 나오는데 {st['hall']}번 방에 공중을 때리는 세트가 없습니다")
        if {st["hall"] for st in self.stages} != set(range(1, len(self.halls) + 1)):
            f.add("단계", "stages.*.hall", "한 번도 안 열리는 방이 있습니다")
        if max(worth) != worth[-1]:
            f.tell("stages", f"적의 체력 합은 {worth.index(max(worth)) + 1}단계가 가장 큽니다. 마지막보다 앞이 고비입니다")
        order = ["+".join(dict.fromkeys(k for k, *_x in st["waves"])) for st in self.stages]
        same = max(order, key=order.count)
        if order.count(same) > max(2, len(order) // 2):
            f.tell("stages", f"{order.count(same)}개 단계가 같은 종류({same})입니다. 단계마다 다르게 느껴지는지 보세요")
        for i, hall in enumerate(self.halls, 1):
            for sid in hall["sets"]:
                if "random" in self.sets[sid]:
                    if sid == hall["sets"][0] and self.rules.get("start") == "timer":
                        f.add("세트", f"halls.{i}.sets", "첫 세트는 시간이 다 됐을 때 나가므로 랜덤 상자를 두지 마세요")
                elif not any(st["hall"] == i and sid in st["answer"] for st in self.stages):
                    f.tell(f"halls.{i}.sets", f"'{sid}' 는 이 방의 어느 정답에도 없습니다. 고르면 손해만 보는 세트인지 보세요")
        for key, text in (("flow", "적이 나오는 방식이 모든 단계에서 같습니다"), ("gap", "묶음 사이 시간이 모든 단계에서 같습니다")):
            if len(self.stages) > 3 and len({st[key] for st in self.stages}) == 1:
                f.tell(f"stages.*.{key}", text)

    # --- 자리 ---

    def lane_of(self, k):
        return self.seats[k - 1].get("lane", 1)

    def arc(self, x, y, lane=1):
        """길을 따라 잰 거리와 길에서 떨어진 거리."""
        best = (1e9, 0)
        for at, size, (ax, ay), (dx, dy) in along(self.lanes[lane - 1]["line"]):
            t = max(0, min(size, (x - ax) * dx + (y - ay) * dy))
            best = min(best, (math.hypot(x - ax - t * dx, y - ay - t * dy), at + t))
        return best[1], best[0]

    def lane_point(self, s, lane=1):
        rows = along(self.lanes[lane - 1]["line"])
        at, size, (ax, ay), (dx, dy) = next((r for r in rows if r[0] <= s <= r[0] + r[1]), rows[-1] if s > 0 else rows[0])
        return (ax + dx * (s - at), ay + dy * (s - at)), (dx, dy)

    def facing(self, k):
        """자리 가운데의 길 위 점과 적이 가는 방향."""
        lane = self.lane_of(k)
        return self.lane_point(self.arc(*self.seats[k - 1]["at"], lane)[0], lane)

    def reach(self, k):
        """자리가 길을 따라 차지하는 절반 길이."""
        (dx, dy), size = self.facing(k)[1], self.seats[k - 1]["size"]
        return abs(dx) * size[0] / 2 + abs(dy) * size[1] / 2

    def in_line(self, lane):
        """이 길의 자리 번호를 적이 닿는 차례로."""
        return sorted((k for k in range(1, self.n + 1) if self.lane_of(k) == lane), key=lambda k: self.arc(*self.seats[k - 1]["at"], lane)[0])

    def zones(self):
        """자리마다 앞뒤로 하나씩 두는, 나가면 되돌리는 띠."""
        out = {}
        for lane in range(1, len(self.lanes) + 1):
            ks, rows, wide = self.in_line(lane), along(self.lanes[lane - 1]["line"]), self.place["width"] / 2 + 1.5
            # 직각에 가깝게 꺾이는 곳에 띠를 두면 모퉁이로 돌아 나간다. 그런 곳은 피해서 자리 쪽으로 당긴다
            bends = [b[0] for a, b in zip(rows, rows[1:]) if a[3][0] * b[3][0] + a[3][1] * b[3][1] < .5]
            fine = lambda at: all(abs(at - x) >= wide for x in bends)
            s = [self.arc(*self.seats[k - 1]["at"], lane)[0] for k in ks]
            for i, k in enumerate(ks):
                near = s[i] - self.reach(k) - 4 if i == 0 else max((s[i - 1] + s[i]) / 2 + 1.25, s[i] - self.reach(k) - 8)
                far = s[i] + self.reach(k) + 4 if i == len(ks) - 1 else min((s[i] + s[i + 1]) / 2 - 1.25, s[i] + self.reach(k) + 8)
                near = next((x for x in (near + i_ / 2 for i_ in range(24)) if x <= s[i] - self.reach(k) - 2.4 and fine(x)), near)
                far = next((x for x in (far - i_ / 2 for i_ in range(24)) if x >= s[i] + self.reach(k) + 2.4 and fine(x)), far)
                for name, at in (("front", near), ("back", far)):
                    (x, y), (dx, dy) = self.lane_point(at, lane)
                    side = (self.place["width"] / 2 + 1.5) / max(abs(dx), abs(dy)) + 1.75
                    a, b = (1.25, side) if abs(dx) >= abs(dy) else (side, 1.25)
                    out[f"{name}{k}"] = [x - a, y - b, x + a, y + b]
        return dict(sorted(out.items(), key=lambda z: (int(z[0].lstrip("frontback")), z[0] != "front" + z[0].lstrip("frontback"))))

    def goals(self, lane):
        """이 길로 온 적이 차례로 향하는 곳: [(로케이션 이름, 점)]. 끝은 지킬 곳이다. 만난 길은 같은 점을 같은 이름으로 쓴다."""
        row, first = self.lanes[lane - 1], {}
        for j, other in enumerate(self.lanes, 1):
            for m, at in enumerate(other.get("via", []), 1):
                first.setdefault(tuple(at), f"via{j}_{m}")
        return [(first[tuple(at)], at) for at in row.get("via", [])] + [(f"core{row.get('to', 1)}", self.cores[row.get("to", 1) - 1])]

    def legs(self):
        """멈춘 적을 다시 보낼 네모: [(이름, 네모, 갈 곳)]. 갈 곳이 다른 길과 겹치는 네모는 뺀다. 갈 곳이 하나뿐이면 빈 목록이고 맵 전체에서 보낸다."""
        if len(self.cores) == 1 and not any(row.get("via") for row in self.lanes):
            return []
        out, pad = [], self.place["width"] / 2 + 1
        for lane, row in enumerate(self.lanes, 1):
            goals, line = self.goals(lane), row["line"]
            marks = [self.arc(*at, lane)[0] for _n, at in goals[:-1]]
            for m, ((at, size, (ax, ay), _d), (bx, by)) in enumerate(zip(along(line), line[1:]), 1):
                goal = goals[sum(x <= at + size / 2 for x in marks)][0]
                out.append((f"leg{lane}_{m}", [min(ax, bx) - pad, min(ay, by) - pad, max(ax, bx) + pad, max(ay, by) + pad], goal, lane))
        cross = lambda a, b: a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
        return [(n, box, goal) for n, box, goal, lane in out if not any(o[3] != lane and o[2] != goal and cross(box, o[1]) for o in out)]

    def room(self, hall):
        """고르는 방 하나를 통째로 덮는 네모. 방장 자리는 뺀다. 방을 정말 다 덮는지는 ground.check 가 본다."""
        box = lambda pts, r: [min(x for x, _y in pts) - r, min(y for _x, y in pts) - r, max(x for x, _y in pts) + r, max(y for _x, y in pts) + r]
        a, b = box([hall["start"]] + hall["beacons"] + hall["shows"] + [x for job in (self.shop, self.dodge) if job for x in job.spots(hall)], 10), box([self.place["host"][k] for k in ("start", "go")] + self.place["host"].get("modes", []), 3)
        if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
            # 겹치면 가장 덜 깎이는 쪽을 당긴다
            cut = min((abs(a[i] - b[(i + 2) % 4]), i) for i in range(4))[1]
            a[cut] = b[(cut + 2) % 4]
        return a

    def troops(self):
        """세트에서 나오는 유닛 번호. 시즈 모드로 바뀐 것과 자리 표시도 넣는다."""
        ids = {self.units[k]["id"] for s in self.sets.values() for k in s.get("units", {})}
        ids |= {MERGE[i] for i in ids if i in MERGE} | ({self.units[w[0]]["id"] for st in self.stages for w in st["waves"]} if 63 in ids else set()) | ({40} if ids & {45, 49} else set())
        ids |= {self.units[k]["id"] for k in (self.shop.sold() if self.shop else [])}
        return sorted(ids | {SIEGE[i] for i in ids if i in SIEGE} | {self.mark} | ({MINE} if ids & {2, 19} else set()))

    def samples(self):
        """비콘 옆에 세우는 견본: 방마다 [(유닛 번호, x, y)]."""
        out = []
        for i, hall in enumerate(self.halls, 1):
            out.append([])
            rows_ = [(at, self.group(sid)) for at, sid in zip(hall["shows"], hall["sets"])] + (self.shop.samples(i) if self.shop else [])
            for (x, y), group in rows_:
                rows = [k for k, n in group.items() for _ in range(min(n, 6))][:12]
                wide = 4 if len(rows) > 4 else max(1, len(rows))
                out[-1] += [(self.units[k]["id"], x + (i % wide - (wide - 1) / 2) * 1.2, y + (i // wide - (len(rows) - 1) // wide / 2) * 1.2) for i, k in enumerate(rows)]
        return out

    def left_behind(self):
        """도중에 나간 사람이 남기는 유닛: (맵 어디서나 치울 번호, 처음부터 중립인 것도 있어 free 네모에서만 치울 번호, 그 네모들).

        나간 사람의 유닛은 중립이 되어 견본과 주인이 같아진다. 그래서 처음부터 중립인 유닛의 둘레를 뺀 나머지 땅을 네모로 나눈다.
        """
        works = [self.units[k]["id"] for k in ("work", "frame") if self.build and k in self.build.added]
        ids = works + self.troops() + [self.units["picker"]["id"]] + ([self.units[self.dodge.o["runner"]]["id"]] if self.dodge else []) + ([108, 109] if self.silos else [])
        still = self.samples() + [[(u, x, y)] for u, x, y, owner in self.extra_units if owner == 12]
        still = [rows for rows in ([r for r in rows if r[0] in ids] for rows in still) if rows]
        shared = {u for rows in still for u, _x, _y in rows}
        holes = []
        for rows in still:                                  # 타일에 맞춰 넓혀야 실처럼 가는 네모가 안 생긴다
            xs, ys = [x for _u, x, _y in rows], [y for _u, _x, y in rows]
            holes.append([math.floor(min(xs) - ROOM), math.floor(min(ys) - ROOM), math.ceil(max(xs) + ROOM), math.ceil(max(ys) + ROOM)])
        return [u for u in ids if u not in shared], [u for u in ids if u in shared], around_holes(self.w, self.h, holes) if holes else []

    def locations(self):
        """이름 → [왼쪽, 위, 오른쪽, 아래] 타일."""
        def around(p, w, h=None):
            h = w if h is None else h
            return [p[0] - w, p[1] - h, p[0] + w, p[1] + h]
        p, out = self.place, {"camp": self.place["camp"]}
        out.update({f"gate{j}": lane["gate"] for j, lane in enumerate(self.lanes, 1)})
        out.update({f"core{i}": around(at, 5) for i, at in enumerate(self.cores, 1)})
        for j in range(1, len(self.lanes) + 1):
            out.update({name: around(at, p["width"] / 2 + 1) for name, at in self.goals(j)[:-1]})
        out.update({name: box for name, box, _goal in self.legs()})
        for k, seat in enumerate(self.seats, 1):
            out[f"seat{k}"] = around(seat["at"], seat["size"][0] / 2, seat["size"][1] / 2)
            out[f"board{k}"] = around(p["board"][k - 1], 1)
        out.update(self.zones())
        out["host"] = around(p["host"]["start"], 1)
        out["go"] = around(p["host"]["go"], 1.5, 1)
        out.update({f"mode{i}": around(at, 1.5, 1) for i, at in enumerate(p["host"].get("modes", []) if len(self.modes) > 1 else [], 1)})
        for i, wall in enumerate(p["walls"], 1):
            xs, ys = [a[0] for a in wall["at"]], [a[1] for a in wall["at"]]
            out[f"wall{i}"] = [min(xs) - 1, min(ys) - 1, max(xs) + 1, max(ys) + 1]
        for i, hall in enumerate(self.halls, 1):
            out[f"hall{i}"] = around(hall["start"], 1)
            out[f"room{i}"] = self.room(hall)
            for j, b in enumerate(hall["beacons"], 1):
                out[f"pick{i}_{j}"] = around(b, 1.5, 1)
        for job in (self.build, self.shop, self.dodge):
            if job:
                job.locations(out)
        out.update({f"free{i}": box for i, box in enumerate(self.left_behind()[2], 1)})
        clash = set(out) & set(self.places)
        if clash:
            raise RecipeError("이미 쓰는 로케이션 이름입니다: " + ", ".join(sorted(clash)))
        return {n: [max(0, min(v, (self.w, self.h)[i % 2])) for i, v in enumerate(b)] for n, b in {**out, **self.places}.items()}

    def _check_places(self):
        f, L, p = self.faults, LIMITS, self.place
        inside = lambda pt, edge=1: edge <= pt[0] <= self.w - edge and edge <= pt[1] <= self.h - edge
        points = [(f"places.cores.{i}", v, 3) for i, v in enumerate(self.cores, 1)] + [(f"places.lanes.{j}.{k}.{i}", v, 2) for j, row in enumerate(self.lanes, 1) for k in ("line", "via") for i, v in enumerate(row.get(k, []), 1)]
        points += [(f"places.seats.{i}.at", s["at"], 4) for i, s in enumerate(self.seats, 1)]
        points += [(f"places.board.{i}", v, 2) for i, v in enumerate(p["board"], 1)] + [(f"places.host.{k}", v, 2) for k, v in [("start", p["host"]["start"]), ("go", p["host"]["go"])] + [(f"modes.{i}", v) for i, v in enumerate(p["host"].get("modes", []), 1)]]
        for i, hall in enumerate(self.halls, 1):
            points += [(f"halls.{i}.start", hall["start"], 2)]
            points += [(f"halls.{i}.{k}.{j}", v, 2) for k in ("beacons", "shows") for j, v in enumerate(hall[k], 1)]
        points += [(f"places.silos.{i}", v, 2) for i, v in enumerate(self.silos, 1)]
        if self.dodge:
            o = self.dodge.o
            points += [("dodge.start", o["start"], 1)] + [(f"dodge.doors.{i}", v[1:], 2) for i, v in enumerate(o["doors"], 1)] + [(f"dodge.zones.{i}", v, 0) for i, b in enumerate(o["zones"], 1) for v in (b[:2], b[2:])] + [("dodge.goal", v, 0) for v in (o["goal"][:2], o["goal"][2:])]
        points += [("places.camp", v, 1) for v in (p["camp"][:2], p["camp"][2:])] + [(f"places.lanes.{j}.gate", v, 1) for j, row in enumerate(self.lanes, 1) for v in (row["gate"][:2], row["gate"][2:])]
        for where, pt, edge in points:
            if not inside(pt, edge):
                f.add("자리", where, f"맵 밖이거나 가장자리에 너무 붙었습니다 (맵 {self.w}x{self.h}, 지금 {pt})")
        if len(p["board"]) != self.n:
            f.add("자리", "places.board", f"자리 수({self.n})만큼 적으세요")
        for lane, row in enumerate(self.lanes, 1):
            where, ks = f"places.lanes.{lane}", self.in_line(lane)
            s = {k: self.arc(*self.seats[k - 1]["at"], lane) for k in ks}
            for k, last in zip(ks, [None] + ks):
                at, off = s[k]
                if off > p["width"] / 2:
                    f.add("자리", f"places.seats.{k}.at", f"{lane}번 길의 가운데 선에서 {off:.1f}타일 떨어졌습니다. 자리는 길 위에 있어야 적과 만납니다")
                if last:
                    gap, need = at - s[last][0], max(L["seat_spacing"], self.reach(k) + self.reach(last) + 5)
                    if gap < need:
                        f.add("자리", f"places.seats.{k}.at", f"{last}번 자리에서 길을 따라 {gap:.0f}타일입니다. {need:.0f}타일은 띄우세요. 가까우면 되돌리는 띠가 자리를 덮습니다")
            total = sum(x[1] for x in along(row["line"]))
            gate_at, core = max(self.arc(x, y, lane)[0] for x in row["gate"][::2] for y in row["gate"][1::2]), self.goals(lane)[-1][1]
            core_at = self.arc(*core, lane)[0]
            if s[ks[0]][0] - self.reach(ks[0]) - 6 < gate_at:
                f.add("자리", f"places.seats.{ks[0]}.at", "적이 나오는 곳에 너무 가깝습니다. 자리 앞 끝에서 6타일은 띄우세요")
            if s[ks[-1]][0] + self.reach(ks[-1]) + 10.5 > core_at:
                f.add("자리", f"places.seats.{ks[-1]}.at", "지킬 곳에 너무 가깝습니다. 자리 뒤 끝에서 11타일은 띄우세요")
            if core_at < total - 6 or math.dist(core, row["line"][-1]) > 6:
                f.add("자리", where, "길의 마지막 점이 to 의 지킬 곳과 떨어져 있습니다. 맞추세요")
            for m, at in enumerate(row.get("via", []), 1):
                if self.arc(*at, lane)[1] > 2:
                    f.add("자리", f"{where}.via.{m}", "이 길의 가운데 선에서 벗어났습니다. line 위의 점으로 적으세요")
            for j, other in enumerate(self.lanes[lane:], lane + 1):
                a, b = row["gate"], other["gate"]
                if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                    f.add("자리", f"places.lanes.{j}.gate", f"{lane}번 길의 나오는 곳과 겹칩니다. 겹치면 어느 길로 보낼지 못 가립니다. 한 광장에서 갈라지는 길이라도 네모를 나누세요")
        boxes = self.locations()
        free = [b for n, b in boxes.items() if n.startswith("free") and n not in self.places]
        for name, where in [("camp", "places.camp")] + [(f"seat{k}", f"places.seats.{k}.at") for k in range(1, self.n + 1)]:
            a = boxes[name]
            covered = sum(max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1])) for b in free)
            if free and covered < (a[2] - a[0]) * (a[3] - a[1]) - 1e-6:
                f.add("자리", where, f"견본이나 처음부터 중립인 유닛과 {ROOM}타일 안으로 붙어 있습니다. 도중에 나간 사람의 부대를 가려 치울 수 없으니 벌리세요")
        for z in self.zones():
            for other in [n for n in boxes if n.startswith(("gate", "core", "seat")) and n not in self.places]:
                a, b = boxes[z], boxes[other]
                if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                    f.add("자리", f"places.seats.{z.lstrip('frontback')}", f"되돌리는 띠가 {other} 와 겹칩니다. 자리 사이를 벌리거나, 길이 되돌아오는 곳이면 두 길 사이를 {p['width'] + 6}타일 넘게 띄우세요")

    # --- 글 ---

    def set_text(self, sid):
        return ", ".join(self.say("count", name=self.label(k), n=n) for k, n in self.group(sid).items())

    def foe_text(self, st, more=1):
        return ", ".join(self.say("count", name=self.label(k), n=n) for k, n in self.foes(st, more).items())

    def say(self, text, /, **extra):
        text = self.theme[text] if isinstance(self.theme.get(text), str) else text
        values = {**{k: self.label(k) for k in self.units}, "stages": len(self.stages), "seats": self.n, "picks": self.picks, "leaks": self.leaks, "life": self.modes[self.usual - 1]["life"], "from": self.dodge.o["from"] if self.dodge else 0, "nuke_seconds": self.nuke_seconds, **(self.build.values() if self.build else {}), **(self.shop.values() if self.shop else {}), **extra}

        def fill(m):
            word, tail = m[1], m[2] or ""
            if word not in values:
                raise RecipeError(f"모르는 자리표시입니다: ${{{word}}} (글: {text[:30]}). 쓸 수 있는 것: {', '.join(values)}")
            return with_particle(str(values[word]), tail) if tail else str(values[word])
        # ${이름} 뒤에 바로 붙은 조사는 받침에 맞춰 바꾼다
        text = re.sub(r"\$\{(\w+)\}(?:(으로|로|을|를|이|가|은|는)(?![가-힣]))?", fill, text)
        if '"' in text:
            raise RecipeError("글에는 큰따옴표를 쓸 수 없습니다: " + text[:30])
        return text

    def line(self, text, /, **extra):
        return self.say(text, **extra).replace("\n", "\\r\\n")

    def _check_theme(self):
        f = self.faults
        texts = [(f"theme.{k}", v) for k, v in self.theme.items() if isinstance(v, str)]
        texts += [(f"theme.{k}.{i}", x) for k in ("players", "briefing") for i, x in enumerate(self.theme[k], 1)]
        texts += [(f"sets.{k}.note", s["note"]) for k, s in self.sets.items()] + [(f"stages.{i}.tip", s["tip"]) for i, s in enumerate(self.stages, 1) if "tip" in s]
        texts += [(f"places.seats.{i}.{k}", s[k]) for i, s in enumerate(self.seats, 1) for k in ("name", "note")]
        texts += [(f"rules.modes.{i}.{k}", m[k]) for i, m in enumerate(self.modes, 1) for k in ("name", "say")]
        texts += (self.build.texts() if self.build else []) + (self.shop.texts() if self.shop else [])
        for where, text in texts:
            if re.search(r"을\(를\)|이\(가\)|은\(는\)|\(으\)로|을/를|이/가", text):
                f.add("글", where, "'을(를)' 같은 꼴이 화면에 나옵니다. ${이름} 뒤에 '을' 만 붙이면 받침에 맞춰 바뀝니다")
            if re.search(r"TODO|여기에|예시 글|\?\?\?", text):
                f.add("글", where, "아직 안 쓴 글 같습니다. 맵에 맞는 문장을 쓰세요")
            if '"' in text:
                f.add("글", where, "큰따옴표는 쓸 수 없습니다")
        for key in sorted({k for s in self.sets.values() for k in s.get("units", {})} | {k for st in self.stages for k, *_x in st["waves"]}):
            if not COLOR.sub("", self.label(key)).strip():
                f.add("글", f"units.{key}.name", "이름이 비어 있습니다. 상자에서 나온 것이나 상을 알리는 글이 빈칸이 됩니다. 이름을 적거나 칸을 지우세요")
        for sid, spec in self.sets.items():
            if "units" in spec and not any(n > 0 for n in spec["units"].values()):
                f.add("세트", f"sets.{sid}.units", f"유닛이 하나도 없어 무엇이 나왔는지 알릴 말이 없습니다. 꽝은 랜덤 상자나 상에 \"{NOTHING}\" 로 적으세요")
        for where, text in texts:
            odd = colors(text) - set(COLORS)
            if odd:
                f.add("글", where, "쓰지 않는 색입니다: " + ", ".join(f"\\x{n:02x}" for n in sorted(odd)) + ". 쓸 수 있는 것: " + ", ".join(f"\\x{n:02x} {w}" for n, w in COLORS.items()))
        if not {3, 6, 7} <= colors(self.theme["objectives"]):
            f.add("글", "theme.objectives", "임무 목표에 색이 모자랍니다. 제목은 \\x03(노랑), 이기는 조건은 \\x07(초록), 지는 조건은 \\x06(빨강)으로 띄우고 \\x02 로 돌아오세요")
        for key in LIT:
            if key in self.theme and not {3, 6, 7} & colors(self.theme[key]):
                f.add("글", f"theme.{key}", "알리는 글인데 색이 없습니다. 중요한 말에 \\x03(알림), \\x06(경고, 실패), \\x07(성공) 가운데 하나를 쓰고 \\x02 로 돌아오세요")
        need = {"stage": ("foes",), "last": ("foes",), "set_line": ("n", "set", "note"), "box_line": ("n", "note"), "count": ("name", "n"), "choose": ("left",),
                "box": ("set",), "seat": ("seat", "left"), "seat_last": ("seat",), "lineup": ("seat", "player"), "name_set": ("n",), "hold": ("seconds",), "dodge_prize": ("set",)}
        for key, words in need.items():
            for w in words:
                if key in self.theme and f"${{{w}}}" not in self.theme[key]:
                    f.add("글", f"theme.{key}", f"${{{w}}} 가 빠졌습니다. {FORMAT['theme'].get(key) or FORMAT['theme_when'][key]}")
        if len(self.say("title")) > 40:
            f.add("글", "theme.title", "제목이 너무 깁니다. 25자 안쪽으로 줄이세요")

    # --- 예시를 베꼈는지 ---

    def _check_copy(self):
        folder = os.path.join(HERE, "examples")
        for name in sorted(os.listdir(folder)):
            path = os.path.join(folder, name, "design.json")
            if not os.path.isfile(path) or os.path.realpath(path) == os.path.realpath(self.path):
                continue
            other = load(path)

            def rows(d):
                spots = [json.dumps(x) for row in d["places"]["lanes"] for x in row["line"]] + [json.dumps(s["at"]) for s in d["places"]["seats"]] + [json.dumps(b) for h in d["halls"] for b in h["beacons"]]
                return {"places": spots, "stages": [json.dumps(s["waves"]) for s in d["stages"]],
                        "sets": [json.dumps(s.get("units", s.get("random")), sort_keys=True) for s in d["sets"].values()],
                        "theme": [v for k, v in d["theme"].items() if isinstance(v, str) and k not in ("count", "lineup", "set_line", "box_line", "name_set", "name_host", "name_go", "name_mark")]}
            mine, theirs = rows(self.data), rows(other)
            for key, fix in (("places", "구도를 새로 그리세요"), ("stages", "단계를 이 맵의 컨셉에 맞춰 새로 짜세요"), ("sets", "세트를 새로 짜세요"), ("theme", "글을 새로 쓰세요")):
                same = sum(x in theirs[key] for x in mine[key]) / len(mine[key])
                if same > LIMITS["copy"]:
                    self.faults.add("예시와 같음", key, f"예시 {name} 와 {same * 100:.0f}%가 똑같습니다. {fix}.", "copy")
            # 수만 다르고 짜임이 같은 것은 알려 준다
            shape = lambda d: (len(d["places"]["lanes"]), len(d["places"]["seats"]), [tuple(dict.fromkeys(d["units"][w[0]]["id"] for w in st["waves"])) for st in d["stages"]])
            a, b = shape(self.data), shape(other)
            alike = sum(x == y for x, y in zip(a[2], b[2])) / max(1, len(a[2]))
            if a[:2] == b[:2] and alike > .5:
                self.faults.tell("stages", f"예시 {name} 와 길·자리 수가 같고, 단계의 {alike * 100:.0f}%가 같은 종류의 적이 같은 차례로 나옵니다")
