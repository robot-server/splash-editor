"""설계 파일을 읽고, 지형 없이 알 수 있는 잘못을 모두 찾는다. 맵 만들기와 모의가 함께 쓴다."""
import json
import math
import os
import re

HERE = os.path.dirname(os.path.realpath(__file__))
FRAMES = 1000 / 42                  # Fastest 1초의 프레임 수
NONE = 130                          # 무기 없음
FIXED = ("picker", "core", "wall")
SIEGE = {5: 30, 23: 25}             # 탱크 → 편 모습
MINE = 13
ROOM = 2                            # 처음부터 중립인 유닛 둘레로 비워 두는 타일
SIDES = (64, 96, 128)
COLOR = re.compile(r"\\x([01][0-9a-fA-F])|([\x01-\x08\x0b\x0c\x0e-\x1f])")        # 글 안의 색 코드
COLORS = {2: "기본색", 3: "노랑", 4: "흰색", 6: "빨강", 7: "초록"}
# 색으로 띄워야 하는 글. 나머지(이름, 대기실, 브리핑)에는 색이 없어도 된다
LIT = ("start", "host", "stage", "last", "new_hall", "choose", "box", "seat", "seat_last", "ready", "not_ready", "auto", "fight", "leak", "clear", "victory", "defeat")
PARTICLES = {"을": ("을", "를"), "를": ("을", "를"), "이": ("이", "가"), "가": ("이", "가"), "은": ("은", "는"), "는": ("은", "는"),
             "으로": ("으로", "로"), "로": ("으로", "로")}
ADDABLE = {"sets", "halls", "stages", "units", "theme", "locations", "place", "triggers", "options"}


class RecipeError(Exception):
    pass


class Faults:
    """잘못을 종류별로 모아 한꺼번에 알린다. 하나가 다른 것을 가리지 않게 한다."""

    def __init__(self):
        self.rows = []

    def add(self, kind, where, text):
        self.rows.append((kind, where, text))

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
    if kind in ("점들", "낱말들", "글들", "묶음들"):
        if not isinstance(v, list) or not inside(len(v)):
            return f"{size}개짜리 목록이어야 합니다"
        test = {"점들": spot, "낱말들": lambda x: isinstance(x, str) and x, "글들": lambda x: isinstance(x, str) and x.strip(),
                "묶음들": lambda x: isinstance(x, list) and len(x) == 3 and isinstance(x[0], str) and number(x[1], True) and number(x[2], True)
                and x[1] > 0 and x[2] > 0}[kind]
        bad = [x for x in v if not test(x)]
        return f"목록 안에 꼴이 다른 것이 있습니다: {bad[0]}" if bad else None
    if kind == "수표":
        good = isinstance(v, dict) and v and all(number(n, True) and inside(n) for n in v.values())
        return None if good else f"{{유닛: 수}} 꼴이어야 하고 수는 {size}입니다"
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
            if path[0] == "theme" and path[-1] not in FORMAT["theme"]:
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
                if p[0] == "options" and len(p) < 3:         # 선택 항목은 적은 것만 켜진다
                    continue
                need = [r for q, r in rows.items() if fits(q[:len(p)], p)]
                if any(not r[4] for r in need):
                    faults.add("빠진 칸", ".".join(p), need[0][5] if len(need) == 1 else "안의 칸: " + ", ".join(r[0].split(".")[len(p)] for r in need))
    if not isinstance(design, dict):
        return faults.add("값", "설계", "{ } 로 감싼 목록이어야 합니다")
    walk(design, ())
    for key in FORMAT["theme"]:
        if isinstance(design.get("theme"), dict) and key not in design["theme"]:
            faults.add("빠진 칸", f"theme.{key}", FORMAT["theme"][key])
    return exact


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


class Design:
    def __init__(self, path, stats, cast=None, add=()):
        self.path, self.stats, self.faults = os.path.abspath(path), stats, Faults()
        self.data, self.folder = load(self.path), os.path.dirname(self.path)
        self.places, self.extra_units, self.extra_triggers = {}, [], []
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
        self.tileset = TILESETS.index(self.map["tileset"])
        self.seats, self.n = self.place["seats"], len(self.place["seats"])
        self.build = None
        if d.get("options", {}).get("build"):
            import optional
            self.build = optional.Build(self)
        for key, unit in (cast or {}).items():
            self._swap(key, unit)
        self._check_units()
        self.faults.stop()
        self._check_core()
        if self.build:
            self.build.check()
        self._check_places()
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
        found = [i for i, row in CATALOG["units"].items() if plain(word) in (i, plain(row["name"]), plain(self.stats[i]["name"]))]
        if not found:
            why = [g["why"] for g in CATALOG["blocked"] if any(plain(word) in (str(i), plain(self.stats[str(i)]["name"])) for i in g["ids"])]
            raise RecipeError(f"--cast {key}={word}: " + (f"쓸 수 없는 유닛입니다. {why[0]}." if why else "모르는 유닛입니다. --list-units 로 보세요."))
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
        return self.stats[str(s["subunit1"])] if s["subunit1"] != 228 else s

    def name(self, key):
        return self.stats[str(self.units[key]["id"])]["name"]

    def row(self, unit):
        """유닛 목록의 줄. 선택 항목의 일꾼과 건물도 여기서 찾는다."""
        more = CATALOG["build"]
        return CATALOG["units"].get(str(unit)) or more["workers"].get(str(unit)) or more["works"].get(str(unit)) or {}

    def label(self, key):
        return self.units[key].get("name") or CATALOG["units"][str(self.units[key]["id"])]["name"]

    def group(self, set_id):
        return self.sets[set_id].get("units", {})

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
            if "random" in spec and len(spec["random"]) not in (2, 4, 8):
                f.add("세트", f"sets.{sid}.random", "2, 4, 8개여야 고르게 뽑습니다")
            for other in spec.get("random", []):
                if other not in self.sets or "random" in self.sets[other]:
                    f.add("세트", f"sets.{sid}.random", f"'{other}' 는 유닛이 적힌 세트가 아닙니다")
        for i, st in enumerate(self.stages, 1):
            for key, size, _times in st["waves"]:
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
            where, unit = f"units.{key}", str(spec["id"])
            row = CATALOG["units"].get(unit)
            why = [g["why"] for g in CATALOG["blocked"] if spec["id"] in g["ids"]]
            if not row:
                f.add("유닛", where + ".id", f"{self.stats[unit]['name']}({unit}) 은 쓸 수 없습니다. " + (why[0] if why else "이 놀이에서 재 보지 않은 유닛입니다") + ". --list-units 에서 고르세요")
                continue
            want = {"picker": "picker", "core": "core", "wall": "wall"}.get(key)
            side = [want] if want else (["us"] if key in us else []) + (["foe"] if key in foes else [])
            if not side:
                f.add("유닛", where, "세트에도 단계에도 안 나옵니다. 지우거나 쓰세요")
            if len(side) == 2:
                f.add("유닛", where, "막는 쪽과 적이 같은 유닛을 쓰면 능력치를 따로 줄 수 없습니다. 유닛을 나누세요")
            for s in side:
                if s not in row["side"]:
                    f.add("유닛", where + ".id", f"{row['name']} 은 " + {"us": "막는 쪽", "foe": "적", "picker": "고르는 유닛", "core": "라이프 건물", "wall": "바리케이드"}[s] + "으로 쓸 수 없습니다. --list-units 에서 고르세요")
            if spec["id"] in used:
                f.add("유닛", where, f"units.{used[spec['id']]} 와 같은 유닛입니다. 능력치는 유닛 종류마다 하나뿐이라 나중 값만 남습니다. 하나로 합치거나 다른 유닛으로 바꾸세요")
            used[spec["id"]] = key
            gun = self.body(spec["id"])["ground_weapon"]
            if gun == NONE and "hit" in spec:
                f.add("유닛", where + ".hit", "때리지 않는 유닛입니다. 이 칸을 지우세요")
            if gun != NONE and "hit" not in spec:
                f.add("유닛", where + ".hit", "때리는 유닛이라 피해를 적어야 합니다")
            if gun != NONE and gun in guns:
                f.add("유닛", where, f"units.{guns[gun]} 와 같은 무기를 씁니다. 피해는 무기마다 하나뿐이라 다른 유닛으로 바꾸세요")
            guns[gun] = key
        for i, hall in enumerate(self.halls, 1):
            for sid in hall["sets"]:
                if sid not in self.sets:
                    f.add("세트", f"halls.{i}.sets", f"'{sid}' 가 sets 에 없습니다")
            if len(set(hall["sets"])) != len(hall["sets"]):
                f.add("세트", f"halls.{i}.sets", "같은 세트를 두 번 적었습니다")
            for k in ("beacons", "shows"):
                if len(hall[k]) != len(hall["sets"]):
                    f.add("세트", f"halls.{i}.{k}", f"세트 수({len(hall['sets'])})와 같은 수여야 합니다 (지금 {len(hall[k])})")
        for i, st in enumerate(self.stages, 1):
            if st["hall"] > len(self.halls):
                f.add("단계", f"stages.{i}.hall", f"방은 {len(self.halls)}개뿐입니다")
                continue
            if len(st["answer"]) != self.n:
                f.add("단계", f"stages.{i}.answer", f"자리 수({self.n})만큼 적으세요 (지금 {len(st['answer'])}개)")
            for sid in st["answer"]:
                if sid not in self.halls[st["hall"] - 1]["sets"] or "random" in self.sets.get(sid, {}):
                    f.add("단계", f"stages.{i}.answer", f"'{sid}' 는 {st['hall']}번 방에서 고를 수 있는 세트가 아닙니다(랜덤 상자도 안 됩니다)")

    # --- 원본의 핵심에서 벗어났는지 ---

    def foes(self, st):
        """유닛 → 마릿수."""
        out = {}
        for key, size, times in st["waves"]:
            out[key] = out.get(key, 0) + size * times
        return out

    def _check_core(self):
        f, L = self.faults, LIMITS

        def within(kind, where, value, key, unit, fix):
            lo, hi = L[key]
            if not lo <= value <= hi:
                f.add(kind, where, f"{lo}~{hi}{unit}여야 합니다 (지금 {value:g}). {fix}")
        within("핵심", "places.seats", self.n, "seats", "개", "자리 수가 최대 인원입니다")
        within("핵심", "stages", len(self.stages), "stages", "개", "짧으면 힘이 느는 맛이 없고 길면 지칩니다")
        within("핵심", "halls", len(self.halls), "halls", "개", "뒤 단계에서 더 센 세트를 고르는 것이 이 놀이에서 힘이 느는 방법입니다")
        sums = [sum(self.foes(st).values()) for st in self.stages]
        for i, st in enumerate(self.stages, 1):
            within("핵심", f"stages.{i}.waves", sums[i - 1], "stage_foes", "마리", "너무 적으면 물량을 막는 맛이 없고, 너무 많으면 유닛이 안 나옵니다")
            within("핵심", f"stages.{i}.waves", sum(t for _k, _s, t in st["waves"]), "waves", "묶음", "묶음으로 나눠 잇달아 나와야 합니다")
            for key, size, _t in st["waves"]:
                within("단계", f"stages.{i}.waves", size, "wave_size", "마리", f"{key} 한 묶음의 마릿수입니다")
            if st["hall"] < self.stages[max(0, i - 2)]["hall"]:
                f.add("핵심", f"stages.{i}.hall", "앞 단계보다 약한 방으로 돌아갑니다. 방은 뒤로 갈수록 세져야 합니다")
        if {st["hall"] for st in self.stages} != set(range(1, len(self.halls) + 1)):
            f.add("핵심", "stages.*.hall", "한 번도 안 열리는 방이 있습니다")
        worth = [sum(n * (self.units[k]["hp"] + self.units[k].get("shields", 0)) for k, n in self.foes(st).items()) for st in self.stages]
        if worth[-1] < worth[0] * L["growth"]:
            f.add("핵심", "stages", f"마지막 단계 적의 체력 합이 첫 단계의 {worth[-1] / worth[0]:.1f}배입니다. {L['growth']}배가 넘어야 뒤로 갈수록 조여 옵니다")
        if max(worth) != worth[-1]:
            f.add("핵심", "stages", f"적의 체력 합이 가장 큰 단계가 {worth.index(max(worth)) + 1}단계입니다. 마지막 단계가 가장 세야 합니다")
        every = {}
        for st in self.stages:
            for k, n in self.foes(st).items():
                every[k] = every.get(k, 0) + n
        top = max(every, key=every.get)
        if every[top] < sum(every.values()) * L["swarm_share"]:
            f.add("핵심", "stages", f"가장 많이 나오는 {self.label(top)} 이 전체의 {every[top] * 100 // sum(every.values())}%뿐입니다. 한 종류가 떼로 몰려와야 하니 절반을 넘기세요")
        mixed = [s for s in self.sets if len(self.group(s)) > 1]
        plain = [s for s in self.sets if self.group(s)]
        if len(mixed) * 2 < len(plain):
            f.add("핵심", "sets", f"여러 유닛을 섞은 세트가 {len(plain)}개 가운데 {len(mixed)}개뿐입니다. 섞인 세트를 통째로 고르는 놀이라 절반은 섞으세요")
        for i, hall in enumerate(self.halls, 1):
            for sid in hall["sets"]:
                if "random" in self.sets[sid]:
                    if sid == hall["sets"][0]:
                        f.add("세트", f"halls.{i}.sets", "첫 세트는 시간이 다 됐을 때 나가므로 랜덤 상자를 두지 마세요")
                    continue
                if not any(st["hall"] == i and sid in st["answer"] for st in self.stages):
                    f.add("세트", f"halls.{i}.sets", f"'{sid}' 가 이 방의 어느 정답에도 없습니다. 쓸 데가 있는 단계를 만들거나 세트를 바꾸세요")
        if not any("random" in s for s in self.sets.values()):
            f.add("핵심", "sets", "랜덤 상자가 없습니다. random 을 적은 세트를 적어도 한 방에 두세요")

    # --- 자리 ---

    def arc(self, x, y):
        """길을 따라 잰 거리와 길에서 떨어진 거리."""
        best = (1e9, 0)
        for at, size, (ax, ay), (dx, dy) in along(self.place["lane"]):
            t = max(0, min(size, (x - ax) * dx + (y - ay) * dy))
            best = min(best, (math.hypot(x - ax - t * dx, y - ay - t * dy), at + t))
        return best[1], best[0]

    def lane_point(self, s):
        rows = along(self.place["lane"])
        at, size, (ax, ay), (dx, dy) = next((r for r in rows if r[0] <= s <= r[0] + r[1]), rows[-1] if s > 0 else rows[0])
        return (ax + dx * (s - at), ay + dy * (s - at)), (dx, dy)

    def reach(self, k):
        """자리가 길을 따라 차지하는 절반 길이."""
        seat = self.seats[k - 1]
        dx, dy = self.lane_point(self.arc(*seat["at"])[0])[1]
        return abs(dx) * seat["size"][0] / 2 + abs(dy) * seat["size"][1] / 2

    def zones(self):
        """자리마다 앞뒤로 하나씩 두는, 나가면 되돌리는 띠."""
        s = [self.arc(*seat["at"])[0] for seat in self.seats]
        out = {}
        for k in range(1, self.n + 1):
            near = s[k - 1] - self.reach(k) - 4 if k == 1 else (s[k - 2] + s[k - 1]) / 2 + 1.25
            far = s[k - 1] + self.reach(k) + 4 if k == self.n else (s[k - 1] + s[k]) / 2 - 1.25
            for name, at in (("front", near), ("back", far)):
                (x, y), (dx, dy) = self.lane_point(at)
                wide = (self.place["width"] / 2 + 1.5) / max(abs(dx), abs(dy)) + 1
                a, b = (1.25, wide) if abs(dx) >= abs(dy) else (wide, 1.25)
                out[f"{name}{k}"] = [x - a, y - b, x + a, y + b]
        return out

    def room(self, hall):
        """고르는 방 하나를 통째로 덮는 네모. 방장 자리는 뺀다. 방을 정말 다 덮는지는 ground.check 가 본다."""
        box = lambda pts, r: [min(x for x, _y in pts) - r, min(y for _x, y in pts) - r, max(x for x, _y in pts) + r, max(y for _x, y in pts) + r]
        a, b = box([hall["start"]] + hall["beacons"] + hall["shows"], 10), box(list(self.place["host"].values()), 3)
        if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
            # 겹치면 가장 덜 깎이는 쪽을 당긴다
            cut = min((abs(a[i] - b[(i + 2) % 4]), i) for i in range(4))[1]
            a[cut] = b[(cut + 2) % 4]
        return a

    def troops(self):
        """세트에서 나오는 유닛 번호. 시즈 모드로 바뀐 것과 자리 표시도 넣는다."""
        ids = {self.units[k]["id"] for s in self.sets.values() for k in s.get("units", {})}
        return sorted(ids | {SIEGE[i] for i in ids if i in SIEGE} | {MINE})

    def samples(self):
        """비콘 옆에 세우는 견본: 방마다 [(유닛 번호, x, y)]."""
        out = []
        for hall in self.halls:
            out.append([])
            for (x, y), sid in zip(hall["shows"], hall["sets"]):
                rows = [k for k, n in self.group(sid).items() for _ in range(min(n, 6))][:12]
                wide = 4 if len(rows) > 4 else max(1, len(rows))
                out[-1] += [(self.units[k]["id"], x + (i % wide - (wide - 1) / 2) * 1.2, y + (i // wide - (len(rows) - 1) // wide / 2) * 1.2) for i, k in enumerate(rows)]
        return out

    def left_behind(self):
        """도중에 나간 사람이 남기는 유닛: (맵 어디서나 치울 번호, 처음부터 중립인 것도 있어 free 네모에서만 치울 번호, 그 네모들).

        나간 사람의 유닛은 중립이 되어 견본과 주인이 같아진다. 그래서 처음부터 중립인 유닛의 둘레를 뺀 나머지 땅을 네모로 나눈다.
        """
        works = [self.units[k]["id"] for k in ("work", "frame") if self.build and k in self.build.added]
        ids = works + self.troops() + [self.units["picker"]["id"]]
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
        p, out = self.place, {"gate": self.place["gate"], "core": around(self.place["core"], 5), "camp": self.place["camp"]}
        for k, seat in enumerate(self.seats, 1):
            out[f"seat{k}"] = around(seat["at"], seat["size"][0] / 2, seat["size"][1] / 2)
            out[f"board{k}"] = around(p["board"][k - 1], 1)
        out.update(self.zones())
        out["host"] = around(p["host"]["start"], 1)
        for name in ("easy", "normal", "hard", "go"):
            out[name] = around(p["host"][name], 1.5, 1)
        for i, wall in enumerate(p["walls"], 1):
            xs, ys = [a[0] for a in wall["at"]], [a[1] for a in wall["at"]]
            out[f"wall{i}"] = [min(xs) - 1, min(ys) - 1, max(xs) + 1, max(ys) + 1]
        for i, hall in enumerate(self.halls, 1):
            out[f"hall{i}"] = around(hall["start"], 1)
            out[f"room{i}"] = self.room(hall)
            for j, b in enumerate(hall["beacons"], 1):
                out[f"pick{i}_{j}"] = around(b, 1.5, 1)
        if self.build:
            self.build.locations(out)
        out.update({f"free{i}": box for i, box in enumerate(self.left_behind()[2], 1)})
        clash = set(out) & set(self.places)
        if clash:
            raise RecipeError("이미 쓰는 로케이션 이름입니다: " + ", ".join(sorted(clash)))
        return {n: [max(0, min(v, (self.w, self.h)[i % 2])) for i, v in enumerate(b)] for n, b in {**out, **self.places}.items()}

    def _check_places(self):
        f, L, p = self.faults, LIMITS, self.place
        inside = lambda pt, edge=1: edge <= pt[0] <= self.w - edge and edge <= pt[1] <= self.h - edge
        points = [("places.core", p["core"], 3)] + [(f"places.lane.{i}", v, 2) for i, v in enumerate(p["lane"], 1)]
        points += [(f"places.seats.{i}.at", s["at"], 4) for i, s in enumerate(self.seats, 1)]
        points += [(f"places.board.{i}", v, 2) for i, v in enumerate(p["board"], 1)] + [(f"places.host.{k}", v, 2) for k, v in p["host"].items()]
        for i, hall in enumerate(self.halls, 1):
            points += [(f"halls.{i}.start", hall["start"], 2)]
            points += [(f"halls.{i}.{k}.{j}", v, 2) for k in ("beacons", "shows") for j, v in enumerate(hall[k], 1)]
        points += [(f"places.{k}", v, 1) for k in ("gate", "camp") for v in (p[k][:2], p[k][2:])]
        for where, pt, edge in points:
            if not inside(pt, edge):
                f.add("자리", where, f"맵 밖이거나 가장자리에 너무 붙었습니다 (맵 {self.w}x{self.h}, 지금 {pt})")
        if len(p["board"]) != self.n:
            f.add("자리", "places.board", f"자리 수({self.n})만큼 적으세요")
        for i, w in enumerate(p["walls"], 1):
            if w["keep"] not in ("easy", "normal"):
                f.add("자리", f"places.walls.{i}.keep", "easy 나 normal 이어야 합니다")
        if {w["keep"] for w in p["walls"]} != {"easy", "normal"}:
            f.add("핵심", "places.walls", "바리케이드는 keep 이 easy 인 것과 normal 인 것이 하나씩은 있어야 난이도 셋이 달라집니다")
        s = [self.arc(*seat["at"]) for seat in self.seats]
        for i, (at, off) in enumerate(s, 1):
            if off > p["width"] / 2:
                f.add("핵심", f"places.seats.{i}.at", f"길 가운데 선에서 {off:.1f}타일 떨어졌습니다. 자리는 길 위에 있어야 합니다")
            if i > 1:
                gap, (lo, hi) = at - s[i - 2][0], L["seat_spacing"]
                if gap <= 0:
                    f.add("핵심", f"places.seats.{i}.at", "앞 자리보다 적 나오는 곳에 가깝습니다. 적이 닿는 차례로 적으세요")
                elif not max(lo, self.reach(i) + self.reach(i - 1) + 5) <= gap <= hi:
                    f.add("자리", f"places.seats.{i}.at", f"앞 자리에서 길을 따라 {gap:.0f}타일입니다. {max(lo, self.reach(i) + self.reach(i - 1) + 5):.0f}~{hi} 여야 합니다. "
                          "가까우면 되돌리는 띠가 자리를 덮고, 멀면 서로 못 돕습니다")
        total = sum(r[1] for r in along(p["lane"]))
        gate_at, core_at = (max(self.arc(x, y)[0] for x in p["gate"][::2] for y in p["gate"][1::2]), self.arc(*p["core"])[0])
        if s[0][0] - self.reach(1) - 6 < gate_at:
            f.add("자리", "places.seats.1.at", "적이 나오는 곳에 너무 가깝습니다. 자리 앞 끝에서 6타일은 띄우세요")
        if s[-1][0] + self.reach(self.n) + 10.5 > core_at:
            f.add("자리", f"places.seats.{self.n}.at", "라이프에 너무 가깝습니다. 자리 뒤 끝에서 11타일은 띄우세요")
        if core_at < total - 6:
            f.add("자리", "places.core", "길 끝에 있지 않습니다. places.lane 의 마지막 점과 맞추세요")
        boxes = self.locations()
        free = [b for n, b in boxes.items() if n.startswith("free") and n not in self.places]
        for name, where in [("camp", "places.camp")] + [(f"seat{k}", f"places.seats.{k}.at") for k in range(1, self.n + 1)]:
            a = boxes[name]
            covered = sum(max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1])) for b in free)
            if free and covered < (a[2] - a[0]) * (a[3] - a[1]) - 1e-6:
                f.add("자리", where, f"견본이나 처음부터 중립인 유닛과 {ROOM}타일 안으로 붙어 있습니다. 도중에 나간 사람의 부대를 가려 치울 수 없으니 벌리세요")
        for z in self.zones():
            for other in ["gate", "core"] + [f"seat{k}" for k in range(1, self.n + 1)]:
                a, b = boxes[z], boxes[other]
                if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                    f.add("자리", f"places.seats.{z[-1]}", f"되돌리는 띠가 {other} 와 겹칩니다. 자리 사이를 벌리거나, 길이 되돌아오는 곳이면 두 길 사이를 {p['width'] + 6}타일 넘게 띄우세요")

    # --- 글 ---

    def set_text(self, sid):
        return ", ".join(self.say("count", name=self.label(k), n=n) for k, n in self.group(sid).items())

    def foe_text(self, st):
        return ", ".join(self.say("count", name=self.label(k), n=n) for k, n in self.foes(st).items())

    def say(self, text, /, **extra):
        text = self.theme[text] if isinstance(self.theme.get(text), str) else text
        values = {**{k: self.label(k) for k in self.units}, "stages": len(self.stages), "seats": self.n, "normal_life": self.rules["normal_life"], "hard_life": self.rules["hard_life"], **(self.build.values() if self.build else {}), **extra}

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
        texts += self.build.texts() if self.build else []
        for where, text in texts:
            if re.search(r"을\(를\)|이\(가\)|은\(는\)|\(으\)로|을/를|이/가", text):
                f.add("글", where, "'을(를)' 같은 꼴이 화면에 나옵니다. ${이름} 뒤에 '을' 만 붙이면 받침에 맞춰 바뀝니다")
            if re.search(r"TODO|여기에|예시 글|\?\?\?", text):
                f.add("글", where, "아직 안 쓴 글 같습니다. 맵에 맞는 문장을 쓰세요")
            if '"' in text:
                f.add("글", where, "큰따옴표는 쓸 수 없습니다")
        for where, text in texts:
            odd = colors(text) - set(COLORS)
            if odd:
                f.add("글", where, "쓰지 않는 색입니다: " + ", ".join(f"\\x{n:02x}" for n in sorted(odd)) + ". 쓸 수 있는 것: " + ", ".join(f"\\x{n:02x} {w}" for n, w in COLORS.items()))
        if not {3, 6, 7} <= colors(self.theme["objectives"]):
            f.add("글", "theme.objectives", "임무 목표에 색이 모자랍니다. 제목은 \\x03(노랑), 이기는 조건은 \\x07(초록), 지는 조건은 \\x06(빨강)으로 띄우고 \\x02 로 돌아오세요")
        for key in LIT:
            if not {3, 6, 7} & colors(self.theme[key]):
                f.add("글", f"theme.{key}", "알리는 글인데 색이 없습니다. 중요한 말에 \\x03(알림), \\x06(경고, 실패), \\x07(성공) 가운데 하나를 쓰고 \\x02 로 돌아오세요")
        need = {"stage": ("foes",), "last": ("foes",), "set_line": ("n", "set", "note"), "box_line": ("n", "note"), "count": ("name", "n"), "choose": ("left",),
                "box": ("set",), "seat": ("seat", "left"), "seat_last": ("seat",), "lineup": ("seat", "player"), "name_set": ("n",)}
        for key, words in need.items():
            for w in words:
                if f"${{{w}}}" not in self.theme[key]:
                    f.add("글", f"theme.{key}", f"${{{w}}} 가 빠졌습니다. {FORMAT['theme'][key]}")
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
                spots = [json.dumps(x) for x in d["places"]["lane"]] + [json.dumps(s["at"]) for s in d["places"]["seats"]] + [json.dumps(b) for h in d["halls"] for b in h["beacons"]]
                return {"places": spots, "stages": [json.dumps(s["waves"]) for s in d["stages"]],
                        "sets": [json.dumps(s.get("units", s.get("random")), sort_keys=True) for s in d["sets"].values()],
                        "theme": [v for k, v in d["theme"].items() if isinstance(v, str) and k not in ("count", "lineup", "set_line", "box_line", "name_set", "name_host", "name_easy", "name_normal", "name_hard", "name_go", "name_mark")]}
            mine, theirs = rows(self.data), rows(other)
            for key, fix in (("places", "구도를 새로 그리세요"), ("stages", "단계를 이 맵의 컨셉에 맞춰 새로 짜세요"), ("sets", "세트를 새로 짜세요"), ("theme", "글을 새로 쓰세요")):
                same = sum(x in theirs[key] for x in mine[key]) / len(mine[key])
                if same > LIMITS["copy"]:
                    self.faults.add("예시와 같음", key, f"예시 {name} 와 {same * 100:.0f}%가 똑같습니다. {fix}")
