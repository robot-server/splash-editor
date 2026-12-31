#!/usr/bin/env python3
"""땅따먹기의 골격. 설계 파일을 받아 맵을 만든다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design 설계.json out.scx
    python3 recipe.py --design 설계.json --check                 # 맵을 내보내지 않고 검사만
    python3 recipe.py --design 설계.json out.scx --keep-refused  # 거절돼도 눈으로 볼 맵을 남긴다

골격에 있는 것: 칸마다 나오는 병력, 빈 칸을 내 것으로 만드는 규칙, 스스로 땅을 넓히는 컴퓨터 상대, 승패, 검사.
설계에서 오는 것: 칸의 수와 모양, 지형, 편, 유닛, 땅을 얻는 법, 칸의 이점, 뒤집는 장치, 이기는 조건, 컴퓨터의 성격, 상점, 글.
정하는 차례는 NOTES.md 에 있다. EUD 는 쓰지 않는다."""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import shutil
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import ground  # noqa: E402
import play  # noqa: E402
import rules  # noqa: E402
import scmap  # noqa: E402
import spawn_spots  # noqa: E402
from design import (BEACONS, FPS, LEVELS, PICKER, TECHS, UPGRADES, Design, Refused, copy_problems, notices, plain, plan_problems, read, rich)  # noqa: E402
from scmap import Cli, CliError  # noqa: E402
from world import parse  # noqa: E402

GUIDE = """설계 파일이 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다.
NOTES.md 의 '새 맵을 설계하는 순서' 를 따라 아래를 정해 JSON 으로 적고 --design 으로 주세요.
  1. 컨셉, 난이도, 인원, 길이      concept, level, players, length
  2. 칸의 구도와 지형             size, cells, roads, ground
  3. 누가 어느 편인가             seats, teams, left
  4. 칸에서 무엇이 나오나         kinds, units, cap
  5. 땅을 얻는 법과 키우는 법      claim
  6. 돈과 뒤집는 장치             money, comeback, landless
  7. 이기는 조건                 win
  8. 컴퓨터가 어떻게 구는가        rivals
  9. 상점, 작은 지도, 업그레이드   shop, panel, upgrades, techs   (없어도 된다)
 10. 글과 소리                  text, sounds
examples/ 는 적는 법을 보는 것이지 기본값이 아닙니다."""


class Builder:
    def __init__(self, path, D):
        self.c, self.D, self.d = Cli(path), D, D.d
        w, h = D.size
        self.c.run("new", path, str(w), str(h), str(D.d["ground"]["tileset"]), "--install", self.c.install)
        if D.d["ground"]["how"] != "네모":              # 붓은 바탕이 깔린 맵에서만 칠해진다
            brush = self.c.terrain_types()[D.d["ground"]["wall"]]
            self.c.run("new", path, str(w), str(h), str(D.d["ground"]["tileset"]), "--install", self.c.install, "--terrain", str(brush))
        self.ids = {int(k): v for k, v in json.loads(self.c.run("unit-stats", self.c.install, "--json")).items()}
        self.stats = play.by_name({str(k): v for k, v in self.ids.items()})
        self.number = {v["name"]: k for k, v in self.ids.items()}

    # -- 놓기 -----------------------------------------------------------
    def objects(self):
        D, d, rows = self.D, self.d, []

        def put(unit, x, y, own, still=False):
            rows.append(f"unit {int(x)} {int(y)} {self.number[unit]} {own - 1} 100 100 100 0 0 {16 if still else 0} -1 nydus")
        for n, s in sorted(D.seats.items()):
            x, y = D.middle(s["home"][0])
            put("Start Location", x, y, n)
        a, b, w, h = d.get("upgrades", {"rect": [0, 0, 0, 0]})["rect"]
        for unit, own, x, y in play.preplaced(D):
            put(unit, x, y, own, unit == PICKER or a * 32 <= x < (a + w) * 32 and b * 32 <= y < (b + h) * 32)
        if D.goods:
            for i, (x, y) in enumerate(D.shop_spots()):
                put(BEACONS[i], x * 32 + 48, y * 32 + 32, 12)
        if D.ups:
            x, y, _w, _h = d["upgrades"]["rect"]
            for j, b in enumerate(D.up_buildings()):
                st = self.stats[b]
                for i, h in enumerate(D.humans):
                    put(b, (x + 1 + 4 * i) * 32 + st["place_w"] * 16, (y + 1 + 3 * j) * 32 + st["place_h"] * 16, h, True)
        for s in d.get("scenery", []):
            st = self.stats[s["unit"]]
            put(s["unit"], s["at"][0] * 32 + st["place_w"] * 16, s["at"][1] * 32 + st["place_h"] * 16, 12, True)
        eyes = [r for r in ("shop", "panel", "upgrades") if r in d]
        for h in D.humans:                               # 처음부터 보여야 하는 곳만 밝힌다. 나머지는 가 봐야 보인다
            for r in eyes:
                x, y, w, hh = d[r]["rect"]
                put("Map Revealer", x * 32 + w * 16, y * 32 + hh * 16, h)
            for c in d.get("seen", []):
                put("Map Revealer", *D.middle(c), h)
        for name, (a, b, c, e) in D.places().items():
            rows.append(f"location {int(a * 32)} {int(b * 32)} {int((a + c) * 32)} {int((b + e) * 32)} 0 {name}")
        x, y, _w, _h = D.hole()
        rows.append(f"location {(x + 3) * 32} {(y + 3) * 32} {(x + 5) * 32} {(y + 5) * 32} 0 목표")
        ground.paste(self.c, D.size, rows)

    # -- 설정 -----------------------------------------------------------
    def settings(self):
        c, D, t = self.c, self.D, self.d["text"]
        c.set_map_name(plain(t["title"]), plain(t["description"], D.values()))
        force = D.forces()
        for n in range(1, 9):
            who = D.seats.get(n, {}).get("who")
            c.edit("player", "set", c.path, str(n), "--race", "테란", "--slot", {"사람": "열림", None: "닫힘"}.get(who, "컴퓨터"), "--force", str(force.get(n, 4)))
        crowded = collections.Counter(force.values())
        team_force = {force[s[0]] for s in D.team_seats.values() if len(s) > 1}
        for n in range(1, 5):
            ally = "on" if n in team_force else "off"
            if n in crowded:
                c.edit("force", "set", c.path, str(n), "--name", plain(t["forces"][sorted(crowded).index(n)]), "--allied-victory", ally, "--shared-vision", ally, "--randomize-start", "off", "--random-allies", ally)

    def define(self, unit, name, spec, cost=(0, 0), can="none"):
        """능력치와 이름. 기본값을 꺼야 지은 이름이 게임에 나온다."""
        row = self.stats[unit]
        own = "hp" in spec
        self.c.edit("unitdef", "set", self.c.path, unit, "--default", "off", "--name", plain(name), "--hp", str(spec.get("hp", max(1, row["hp"]))), "--shields", str(spec.get("shields", 0 if own else row["shields"])),
                    "--armor", str(spec.get("armor", 0 if own else row["armor"])), "--minerals", str(cost[0]), "--gas", "0", "--build-time", str(max(1, cost[1])), "--uses-default", "none", "--buildable", can)

    def abilities(self):
        D, d, c, t = self.D, self.d, self.c, self.d["text"]
        for u, s in D.units.items():
            self.define(u, s["name"], s)
        for k in D.kinds.values():
            self.define(k["building"], D.site_name(k), k)
        for w in D.carriers:
            self.define(w["unit"], w["name"], w)
        if "picker" in t:
            self.define(PICKER, t["picker"], {})
        for i, g in enumerate(D.goods):
            self.define(BEACONS[i], D.price_tag(g["name"], g["price"]), {})
        names = collections.OrderedDict()
        for u in D.ups:
            names[UPGRADES[u["what"]][1]] = u["building"]
        for b in D.up_buildings():
            self.define(b, names.get(b, "업그레이드에 필요한 건물"), {})
        if D.needs_pylon() and not any(k["building"] == "Protoss Pylon" for k in D.kinds.values()):
            self.define("Protoss Pylon", "업그레이드에 필요한 건물", {})
        for s in d.get("scenery", []):
            self.define(s["unit"], s["name"], {})
        for u in D.ups:
            c.edit("upgrade", "set", c.path, str(UPGRADES[u["what"]][0]), "--default-costs", "off", "--minerals", str(u["price"]), "--mineral-factor", str(u["step"]), "--gas", "0", "--gas-factor", "0",
                   "--time", str(round(u["seconds"] * FPS)), "--time-factor", "0", "--start-level", "0", "--max-level", str(u["levels"]))
        c.run("unitdef", "sync-weapons", c.path, c.install, "--in-place")

    def weapons(self):
        """무기 번호 → (피해, 업그레이드마다 오르는 피해)."""
        out = {}
        specs = [(u, s) for u, s in self.D.units.items()] + [(k["building"], {"damage": k.get("damage", 0)}) for k in self.D.kinds.values()]
        for unit, spec in specs:
            for key in ("ground_weapon", "air_weapon"):
                if self.stats[unit].get(key, 130) < 130:
                    out[self.stats[unit][key]] = (spec["damage"], spec.get("bonus", 0))
        for w in self.D.carriers:                        # 일꾼은 땅을 세우는 유닛이다. 싸우지 않게 한다
            if self.stats[w["unit"]].get("ground_weapon", 130) < 130:
                out[self.stats[w["unit"]]["ground_weapon"]] = (0, 0)
        return out

    def patch(self):
        """무기 피해를 적고, 쓰지 않는 생산·업그레이드·기술 버튼을 모두 끈다. 명령으로 하나씩 하면 오래 걸려 CHK 를 고쳐 다시 싼다."""
        ups, techs = {UPGRADES[u["what"]][0] for u in self.D.ups}, {TECHS[t] for t in self.d.get("techs", [])}
        with tempfile.TemporaryDirectory() as tmp:
            chk, new = os.path.join(tmp, "a.chk"), os.path.join(tmp, "a.scx")
            self.c.run("chk", self.c.path, chk)
            with open(chk, "rb") as f:
                raw = bytearray(f.read())
            pos = 0
            while pos + 8 <= len(raw):
                name, size, at = bytes(raw[pos:pos + 4]), struct.unpack_from("<i", raw, pos + 4)[0], pos + 8
                if name == b"UNIx":
                    for weapon, (hit, bonus) in self.weapons().items():
                        struct.pack_into("<H", raw, at + 3648 + 2 * weapon, hit)
                        struct.pack_into("<H", raw, at + 3648 + 260 + 2 * weapon, bonus)
                elif name == b"PUNI":
                    raw[at:at + 228 * 13] = bytes(228 * 13)
                    raw[at + 228 * 13:at + 228 * 25] = bytes([1]) * (228 * 12)      # 모두 맵의 기본값(못 만듦)을 따른다
                elif name == b"PUPx":
                    for i in range(61):
                        if i not in ups:
                            raw[at + 1464 + i] = raw[at + 1525 + i] = 0
                            for p in range(12):
                                raw[at + 1586 + p * 61 + i] = 1
                elif name == b"PTEx":
                    for i in range(44):
                        raw[at + 1056 + i] = raw[at + 1100 + i] = int(i in techs)
                        for p in range(12):
                            raw[at + 1144 + p * 44 + i] = 1
                pos = at + size
            with open(chk, "wb") as f:
                f.write(raw)
            self.c.run("roundtrip", chk, new)
            shutil.copyfile(new, self.c.path)

    def standing_problems(self, extra=()):
        """미리 놓는 땅 유닛의 몸이 벽에 닿으면 시작하자마자 "유닛을 놓을 수 없다" 는 글이 뜨고 안 나온다. 둘이 겹쳐도 한쪽이 밀려나므로 함께 본다."""
        D, bad, bodies = self.D, [], []
        grid = scmap.walk_grid(self.c, self.d["ground"]["tileset"], 0, 0, *D.size)
        rows = [r for r in play.preplaced(D) if not self.stats[r[0]]["flags"] & 1] + [(u["unit"], u["owner"], u["at"][0] * 32 + 16, u["at"][1] * 32 + 16) for u in extra if not self.stats[u["unit"]]["flags"] & 1]
        for unit, own, x, y in rows:
            st = self.stats[unit]
            l, t, r, b = x - st["body"][0], y - st["body"][1], x + st["body"][2], y + st["body"][3]
            if st["flyer"]:
                continue
            if not spawn_spots.stands(grid, st["body"], x, y):
                bad.append(("놓기", f"P{own} {unit}", f"타일 ({x // 32}, {y // 32}) 에서 몸이 벽에 닿습니다. 시작 칸을 넓히거나 troops, guard 의 수를 줄이거나 연못과 벽을 옮기세요."))
            elif any(l <= R and r >= L and t <= B and b >= T for L, T, R, B in bodies):
                bad.append(("놓기", f"P{own} {unit}", f"타일 ({x // 32}, {y // 32}) 에서 다른 유닛과 겹칩니다. 자리를 떼거나 수를 줄이세요."))
            bodies.append((l, t, r, b))
        return bad

    def script(self, extra=()):
        S = rules.Script(self.D)
        text = S.build()
        for path in extra:
            with open(path, encoding="utf-8") as f:
                text += rules.SEP + rules.tokens(f.read().strip(), S)
        names = list(dict.fromkeys(re.findall(r'(?:Set )?Switch\("([^"]+)"', text)))
        if len(names) > 256:
            raise Refused([("설계", "cells", f"스위치가 {len(names)}개라 256개를 넘습니다. 칸을 줄이세요.")])
        for i, name in enumerate(names, 1):
            self.c.edit("switch", "name", self.c.path, str(i), name)
        self.c.apply_triggers(text)
        self.text = text
        t, v = self.d["text"], self.D.values()
        acts = [f'Mission Objectives("{rich(t["goals"], v)}")', f'Show Portrait("{self.D.troops()[0]}", 0)']
        for line in t["briefing"]:
            acts += [f'Text Message("{rich(line, v)}", 5000)', "Wait(5000)"]
        self.c.apply_briefing('Briefing("All players"){\n' + "".join(f"\t{a};\n" for a in acts) + "}")
        return text

    def sound_problems(self):
        bad = []
        for key, (path, _ms) in self.d.get("sounds", {}).items():
            try:
                self.c.run("has-asset", self.c.install, path)
            except CliError:
                bad.append(("소리", f"sounds.{key}", f"설치본에 {path} 가 없습니다. 스타에 원래 있는 소리를 splash-cli has-asset 으로 찾아 적으세요."))
        return bad

    def score_problems(self):
        """부수면 점수가 나는 건물이라야 부순 돈을 준다."""
        if not self.d["money"]["raze"]:
            return []
        return [("설계", f"kinds.{k['id']}.building", f"{k['building']} 은 부숴도 점수가 0 이라 money.raze 를 못 줍니다. 건물을 바꾸거나 raze 를 0 으로 하세요.") for k in self.D.kinds.values() if not self.stats[k["building"]]["destroy_score"]]

    # -- 저장한 맵을 다시 읽어 설계와 견준다 -------------------------------------
    def saved_problems(self):
        D, d, bad = self.D, self.d, []
        with tempfile.TemporaryDirectory() as tmp:
            self.c.run("chk", self.c.path, os.path.join(tmp, "a.chk"))
            with open(os.path.join(tmp, "a.chk"), "rb") as f:
                raw = f.read()
        part, pos = {}, 0
        while pos + 8 <= len(raw):
            size = struct.unpack_from("<i", raw, pos + 4)[0]
            part[raw[pos:pos + 4]] = raw[pos + 8:pos + 8 + size]
            pos += 8 + size
        same = lambda where, want, got: want == got or bad.append(("저장", where, f"설계는 {want} 인데 맵에는 {got} 입니다."))
        force, x = D.forces(), part[b"UNIx"]
        for n in D.seats:
            same(f"P{n} 의 자리", 6 if D.seats[n]["who"] == "사람" else 5, part[b"OWNR"][n - 1])
            same(f"P{n} 의 세력", force[n], part[b"FORC"][n - 1] + 1)
        for unit, spec in [*D.units.items(), *((k["building"], k) for k in D.kinds.values())]:
            u = self.number[unit]
            same(f"{unit} 의 능력치", (0, spec["hp"] * 256, spec.get("shields", 0), spec.get("armor", 0)), (x[u], struct.unpack_from("<I", x, 228 + 4 * u)[0], struct.unpack_from("<H", x, 1140 + 2 * u)[0], x[1596 + u]))
        for weapon, want in self.weapons().items():
            same(f"무기 {weapon} 의 피해", want, (struct.unpack_from("<H", x, 3648 + 2 * weapon)[0], struct.unpack_from("<H", x, 3908 + 2 * weapon)[0]))
        got = collections.Counter((struct.unpack_from("<H", part[b"UNIT"], k + 8)[0], part[b"UNIT"][k + 16] + 1) for k in range(0, len(part[b"UNIT"]), 36))
        want = collections.Counter((self.number[u], own) for u, own, _x, _y in play.preplaced(D))
        for key, n in want.items():
            same(f"놓인 {self.ids[key[0]]['name']} (P{key[1]})", n, got[key])
        text = self.c.trigger_text()
        # 읽어 낸 글은 유닛을 조금 다른 이름으로 부른다. 넣은 트리거와 나란히 놓고 이름을 맞추면서, 줄이 어긋나지 않았는지도 본다
        mine, theirs, alias = parse(self.text), parse(text), {}
        same("트리거의 수", len(mine), len(theirs))
        for a, b in zip(mine, theirs):
            rows = list(zip(a[1] + a[2], b[1] + b[2]))
            if len(a[1]) != len(b[1]) or len(a[2]) != len(b[2]) or any(x[0] != y[0] for x, y in rows):
                bad.append(("저장", "트리거", f"넣은 것과 다르게 저장됐습니다: {a[1][:2]}"))
                break
            alias.update({v: u for x, y in rows for u, v in zip(x[1], y[1]) if u != v and u in self.number})
        for v, u in alias.items():
            text = text.replace(f'"{v}"', f'"{u}"')
        if "Memory" in text:
            bad.append(("저장", "트리거", "EUD 가 들어 있습니다."))
        return bad, text


# ------------------------------------------------------------------ 품질: 봇으로 돌려 재기

HABIT = .2                             # 가만히 있거나 지키기만 할 때 이기는 비율의 상한


def judge(D, stats, walk, text, workers=2, games=12):
    """(보고 글, 문제). 설계가 정한 인원(players)으로 고른 난이도에 맞는가, 몇 명이 앉아도 끝나는가, 가만히 있어도 이기지 않는가."""
    out, bad, H, N = [], [], D.humans, D.d["players"]
    sit_down = lambda n, first, style, people=N: [(play.seated(H, people, i), i, style) for i in range(first, first + n)]
    alone = max(8, 2 * len(H))
    crowd = sit_down(3, 900, "보통", len(H)) if len(H) > N else []
    leave = [(play.seated(H, max(2, N), i), 700 + i, "보통", None, None, (D.d["length"][0] * 30, play.seated(H, max(2, N), i)[i % 2])) for i in range(2)] if len(H) > 1 else []
    jobs = sit_down(games, 0, "보통") + sit_down(6, 0, "가만히") + sit_down(6, 0, "지키기만") + sit_down(4, 0, "서툼") + sit_down(alone, 300, "보통", 1) + crowd + leave
    got = play.measure(D, stats, jobs, walk, text, workers)
    cut = lambda n: [got.pop(0) for _ in range(n)]
    main, idle, sit, slow, solo, many, left = cut(games), cut(6), cut(6), cut(4), cut(alone), cut(len(crowd)), cut(len(leave))
    low, high = LEVELS[D.d["level"]]
    rate = lambda rows: sum(bool(r["won"]) for r in rows) / max(1, len(rows))
    if not low + .1 <= rate(main) <= high - .1:          # 가장자리면 판을 늘려 다시 본다
        main += play.measure(D, stats, sit_down(games * 2, games, "보통"), walk, text, workers)
    if rate(idle) > HABIT or rate(sit) > HABIT:
        more = play.measure(D, stats, sit_down(12, 6, "가만히") + sit_down(12, 6, "지키기만"), walk, text, workers)
        idle, sit = idle + more[:12], sit + more[12:]
    per = lambda: {h: [bool(r["won"]) for r in solo if r["here"][0] == h] for h in H}
    uneven = lambda: max(sum(v) / len(v) for v in per().values()) - min(sum(v) / len(v) for v in per().values())
    if len(H) > 1 and uneven() > .5:                     # 어느 자리만 유난히 지면 판을 늘려 다시 본다
        short = [([h], i, "보통") for h, v in per().items() for i in range(500, 500 + max(0, 12 - len(v)))]
        solo += play.measure(D, stats, short, walk, text, workers)
        if uneven() > .5:
            bad.append(("자리", "seats", "혼자 앉은 자리에 따라 승률이 절반 넘게 벌어집니다: " + ", ".join(f"P{h} {sum(v)}/{len(v)}" for h, v in per().items()) + ". 시작 칸 둘레의 이웃 수, 이점, 컴퓨터까지의 거리를 맞추세요."))
    everyone = main + idle + sit + slow + solo + many + left
    times = sorted(r["minutes"] for r in main)
    mid = times[len(times) // 2]
    out.append(f"  사람 {N}명(웬만큼 하는 사람)이면 사람 쪽이 {rate(main):.0%} 이김, {len(main)}판 (난이도 '{D.d['level']}' 의 폭 {low:.0%}~{high:.0%}) · 서툰 사람들 {rate(slow):.0%}")
    out.append(f"  한 판 가운뎃값 {mid:.1f}분, 열에 여덟이 {times[len(times) // 10]:.1f}~{times[len(times) * 9 // 10]:.1f}분")
    out.append(f"  가만히 {rate(idle):.0%}, 지키기만 {rate(sit):.0%} 이김 · 혼자 {rate(solo):.0%} (기준 아님. 끝까지 가는지만 본다)" + (f" · {len(H)}명 {rate(many):.0%}" if many else ""))
    out.append(f"  유닛은 가장 많을 때 {max(r['peak'] for r in everyone)}기 (셈한 병력 상한 {D.peak()}기)")
    back = turned(main)
    if back:
        out.append(f"  3분의 1쯤에 땅이 가장 많던 자리가 끝에 진 판 {back[0]}/{back[1]} (뒤집기가 되는가)")
    if not low <= rate(main) <= high:
        weak = rate(main) < low
        bad.append(("난이도", "rivals, level, players", f"사람 {N}명으로 {len(main)}판에서 {rate(main):.0%} 이깁니다. '{D.d['level']}' 이면 {low:.0%}~{high:.0%} 여야 합니다. 컴퓨터의 income, think, wait, army, send 를 " + ("약하게" if weak else "세게") + " 하세요. NOTES.md '컴퓨터의 세기' 를 보세요."))
    if not D.d["length"][0] <= mid <= D.d["length"][1]:
        bad.append(("길이", "length", f"가운뎃값이 {mid:.1f}분이라 고른 {D.d['length'][0]}~{D.d['length'][1]}분을 벗어납니다. 길이는 건물 체력(kinds.hp)과 나오는 간격(every), win 이 정합니다."))
    for name, rows in (("가만히 있기", idle), ("지키기만 하기", sit)):
        if rate(rows) > HABIT:
            bad.append(("한 가지만", name, f"{len(rows)}판에서 {rate(rows):.0%} 이깁니다. 땅을 뺏지 않고도 이기는 판입니다. 컴퓨터를 더 부지런하게 하거나 이기는 조건을 올리세요."))
    stuck = [r for r in everyone if not r["over"]]
    if stuck:
        bad.append(("끝", "win, landless", f"{len(everyone)}판 가운데 {len(stuck)}판이 {D.d['length'][1] * 1.5:.0f}분 안에 끝나지 않았습니다. win.time 을 넣거나 win.lands 의 수를 낮추세요."))
    if max(r["peak"] for r in everyone) > 1500:
        bad.append(("한도", "cap", "유닛이 1500기를 넘었습니다."))
    said = collections.Counter(re.sub(r"\\x..", "", t) for r in everyone for (_p, t), n in r["said"].items() for _ in range(min(n, 1)))
    for key in ("take", "lose_land"):
        if not said[re.sub(r"\\x..", "", rich(D.d["text"]["say"][key], D.values()))]:
            bad.append(("놀이", key, "모든 판에서 한 번도 땅이 " + ("서지" if key == "take" else "무너지지") + " 않았습니다."))
    return "\n".join(out), bad


def turned(rows):
    """3분의 1쯤에 앞서던 자리가 끝에는 앞서지 못한 판의 수."""
    n = all_ = 0
    for r in rows:
        c = r["curve"]
        if len(c) < 4:
            continue
        early, late = c[len(c) // 3], c[-1]
        top = max(early, key=early.get)
        all_ += 1
        n += late[top] < max(late.values())
    return (n, all_) if all_ else None


def make(args):
    if not args.design:
        raise Refused(GUIDE)
    if not (args.out or args.check):
        raise Refused("내보낼 맵 경로를 적거나 --check 를 쓰세요.")
    D = Design(read(args.design))
    bad = ground.faults(D)
    try:
        bad += plan_problems(D) + copy_problems(D, args.design, args.against)
    except (KeyError, IndexError, ZeroDivisionError) as e:
        raise Refused(bad + [("설계", "", f"앞의 문제를 고친 뒤 다시 보세요({type(e).__name__} {e}).")])
    if bad:
        raise Refused(bad)
    for x in notices(D):
        print("알림:", x)
    with tempfile.TemporaryDirectory() as tmp:
        b = Builder(os.path.join(tmp, "map.scx"), D)
        ground.Painter(b.c, D).paint()
        walk = ground.walkable(b.c, D)
        extra = []
        for path in args.extra_objects:
            with open(path, encoding="utf-8") as f:
                extra += json.load(f).get("units", [])
        bad = ground.problems(b.c, D, walk) + b.standing_problems(extra) + b.sound_problems() + b.score_problems()
        if args.dump_walk:
            with open(args.dump_walk, "w") as f:
                json.dump(sorted(walk), f)
        if not bad and not args.keep_refused:
            report, more = judge(D, b.stats, walk, None, args.jobs, args.games)
            print(report, flush=True)
            bad += more
        if (bad and not args.keep_refused) or args.check:
            if bad:
                raise Refused(bad)
            return print("설계가 기준을 모두 넘었습니다.")
        for step in (b.settings, b.abilities, b.objects):
            step()
        for path in args.extra_objects:
            with open(path, encoding="utf-8") as f:
                more = json.load(f)
            ground.paste(b.c, D.size, [f"unit {u['at'][0] * 32 + 16} {u['at'][1] * 32 + 16} {b.number[u['unit']]} {u['owner'] - 1} 100 100 100 0 0 0 -1 nydus" for u in more.get("units", [])]
                         + [f"location {x * 32} {y * 32} {(x + w) * 32} {(y + h) * 32} 0 {p['name']}" for p in more.get("locations", []) for x, y, w, h in [p["rect"]]])
        text = b.script(args.extra_triggers)
        b.patch()
        moved = spawn_spots.nudge(b.c.path) if not bad else []
        lost, saved = b.saved_problems()
        if not bad and not lost and not args.keep_refused:      # 저장한 맵에서 다시 읽은 트리거로 돌려 본다
            for r in play.measure(D, b.stats, [([D.humans[0]], 1, "보통"), (D.humans, 2, "보통")], walk, saved, args.jobs):
                if not r["over"]:
                    lost.append(("저장", "트리거", f"저장한 맵의 트리거로 돌리면 사람 {len(r['here'])}명 판이 끝나지 않습니다."))
        if args.dump_triggers:
            with open(args.dump_triggers, "w", encoding="utf-8") as f:
                f.write(text)
        out = re.sub(r"(\.sc[mx])?$", "-거절됨.scx", args.out, count=1) if bad else args.out
        if bad:
            b.c.set_map_name("거절된 설계 (하지 마세요)", "지형과 배치를 눈으로 보려고 남긴 맵입니다.")
        if lost and not bad:
            raise Refused(lost)
        if not b.c.roundtrip():
            raise SystemExit("저장본을 다시 열었더니 달라졌습니다.")
        info = b.c.info()
        shutil.copyfile(b.c.path, out)
        if bad:
            raise Refused([*bad, ("남긴 맵", out, "눈으로 보기만 하세요.")])
    print(f"{args.out}: {info['width']}x{info['height']}, 칸 {len(D.cells)}개, 트리거 {info['triggers']}개, 유닛 {info['units']}개, EUD 없음" + (" (재지 않음. 이대로 내보내지 마세요)" if args.keep_refused else ""))
    for x in moved:
        print("  유닛이 나올 자리:", x)


def main(argv=None):
    ap = argparse.ArgumentParser(description="땅따먹기 맵을 설계 파일로 만든다")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--design", help="설계 JSON. 쓰는 법은 NOTES.md '새 맵을 설계하는 순서'")
    ap.add_argument("--check", action="store_true", help="맵을 내보내지 않고 검사만 한다")
    ap.add_argument("--keep-refused", action="store_true", help="재지 않고 눈으로 볼 맵만 만든다. 거절될 설계면 '<이름>-거절됨.scx' 가 된다")
    ap.add_argument("--against", action="append", default=[], help="닮았는지 견줄 다른 설계 JSON (먼저 만든 맵). 여러 번 쓸 수 있다")
    ap.add_argument("--games", type=int, default=12, help="players 명으로 몇 판을 돌릴지. 기준에 가까우면 세 배로 늘린다")
    ap.add_argument("--jobs", type=int, default=2, help="동시에 돌릴 계산 수")
    ap.add_argument("--extra-triggers", action="append", default=[], help="맨 뒤에 붙일 트리거 글 파일")
    ap.add_argument("--extra-objects", action="append", default=[], help="더 놓을 로케이션과 유닛 JSON")
    ap.add_argument("--dump-walk", help="그린 지형에서 걸을 수 있는 타일을 남길 파일. play.py --walk 에 주면 어림이 실제에 가까워진다")
    ap.add_argument("--dump-triggers", help="트리거 글을 따로 남길 파일")
    make(ap.parse_args(argv))


if __name__ == "__main__":
    try:
        main()
    except (Refused, CliError) as e:
        sys.exit(str(e))
