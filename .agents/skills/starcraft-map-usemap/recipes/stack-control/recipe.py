#!/usr/bin/env python3
"""가스로 세 종족의 부대를 사서 쌓아 가며 라운드를 깨는 개인 컨트롤 맵을 설계 파일에서 만든다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design my.json --check --quick   # 글, 숫자, 땅의 칸만 본다 (바로 끝난다)
    python3 recipe.py --design my.json --check           # 난이도까지 잰다 (1~2분)
    python3 recipe.py --design my.json --land look.scx   # 땅만 그려 본다. 할 수 있는 맵이 아니다
    python3 recipe.py --design my.json out.scx           # 다 재고, 통과하면 만든다

여기 있는 것은 골격이다: 사고, 출전하고, 깨면 똑같이 받고, 잃은 것은 안 돌아오는 규칙과 품질 검사.
싸움터, 파는 유닛, 라운드, 수치, 글은 모두 설계 파일에서 온다. 설계하는 순서는 NOTES.md 에 있다.
"""
from __future__ import annotations

import argparse
import collections
import contextlib
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
sys.path.insert(0, HERE)
import army  # noqa: E402
import campaign  # noqa: E402
import design as plan  # noqa: E402
import land  # noqa: E402
import scmap  # noqa: E402
import spawn_spots  # noqa: E402
import compare_maps  # noqa: E402

FOE = "Player 8"
STARTER, TOKEN = plan.STARTER, plan.TOKEN
BEACONS = {"go": "Terran Beacon", "heal": "Protoss Beacon", "hire": "Zerg Beacon"}
OVERLORD = "Zerg Overlord"
ORDER = """\
설계 파일을 --design 으로 주세요. 정해진 맵은 없습니다. 이 차례로 정합니다 (자세한 것은 NOTES.md).
  1. concept, dilemmas          어떤 상황이고 무엇을 고민하는가
  2. units                      나오는 유닛 전부의 이름과 능력치 (사는 것과 적이 함께 쓴다)
  3. shop                       무엇을 얼마에 파는가, 강화, 종족마다의 인구
  4. start_gas, rounds          라운드마다 무엇이 오고 깨면 가스를 얼마 주는가
  5. players, land              사람 수, 싸움터 한 칸의 모양, 상점 한 칸의 모양, 놓는 자리
  6. text                       화면에 나오는 글 전부
  7. options                    고르는 항목. 없어도 된다
examples/ 의 설계는 보고 배우는 것이지 고쳐 쓰는 바탕이 아닙니다."""

# 사람마다 따로 가는 단계. 산다 → 출전 → 싸운다
SHOP, SPAWN, FIGHT, PAID, DONE = 0, 1, 4, 9, 10
SOUND = r"staredit\\wav\\unit win.wav"


# --- 트리거 글 ---

def esc(text: str) -> str:
    out = []
    for ch in text:
        out.append("\\r\\n" if ch == "\n" else "\\" + ch if ch in '"\\' else f"\\x{ord(ch):02X}" if ord(ch) < 32 else ch)
    return "".join(out)


def trig(owners, conditions, actions, keep=True) -> str:
    who = ",".join(f'"{o}"' for o in owners)
    body = list(actions) + (["Preserve Trigger()"] if keep else [])
    if len(conditions) > 16 or len(body) > 64:
        raise scmap.CliError(f"트리거 하나에 조건 {len(conditions)}개, 동작 {len(body)}개는 못 넣습니다")
    return (f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in body) + "}")


def show(text: str) -> str:
    return f'Display Text Message(Always Display, "{esc(text)}")'


ME = '"Current Player"'


SPARE = ("free1", "free2")


def slots(d: dict, extra_text: str = "") -> dict:
    """죽음 수를 변수로 쓰는 칸. 맵에서 태어나거나 죽을 수 있는 유닛은 피한다."""
    play = {u["unit"] for u in d["units"].values()} | {STARTER, OVERLORD, *BEACONS.values(), "Zerg Larva", "Terran Machine Shop"}
    play |= {n for n, *_ in land.layout(d)} | set(re.findall(r'"([^"]+)"', extra_text))
    pool = scmap.MapResources(in_play=play)
    out = {k: pool.counter(k) for k in ("phase", "tick", "beat")}
    for k in SPARE:                                  # 얹는 트리거가 쓸 빈 칸. 유닛에 따라 모자랄 수 있다
        with contextlib.suppress(scmap.CliError):
            out[k] = pool.counter(k)
    return out


def triggers(d: dict, extra: list[str] = ()) -> str:
    people = [f"Player {i}" for i in range(1, d["players"] + 1)]
    text, rounds, last = d["text"], d["rounds"], len(d["rounds"])
    s = slots(d, "\n".join(extra))
    name = {k: u["unit"] for k, u in d["units"].items()}
    goods = [name[k] for k in d["cost"]]
    opt = d["options"].get("passes")
    if opt:
        goods = goods + [name[opt["unit"]]]
    var = lambda k, how, n, who="Current Player": f'Deaths("{who}", "{s[k]}", {how}, {n})'
    put = lambda k, how, n, who="Current Player": f'Set Deaths("{who}", "{s[k]}", {how}, {n})'
    phase = lambda n: var("phase", "Exactly", n)
    ore = lambda n: f"Accumulate({ME}, Exactly, {n}, ore)"
    say = lambda key, **kw: show(plan.fill(text[key], **kw))
    news = lambda n: plan.fill(text["next"], number=n + 1, last=last, foes=plan.foes_line(d, n), hint=rounds[n]["hint"])
    goal = lambda n: f'Set Mission Objectives("{esc(plan.fill(text["goal"], last=last) + chr(10) + chr(10) + news(n))}")'
    out = []

    # 처음 한 번. AI 스크립트는 시야를 나눠, 기다리는 사람이 남의 싸움을 볼 수 있게 한다
    for p in people:
        out.append(trig([p], ["Always()"],
                        [f'Set Alliance Status("{q}", Ally)' for q in people if q != p]
                        + [f'Run AI Script("+Vi{i}")' for i in range(d["players"]) if people[i] != p]
                        + [f"Set Resources({ME}, Set To, 1, ore)", f'Set Resources({ME}, Set To, {d["start_gas"]}, gas)',
                           goal(0), f'Leader Board Resources("{esc(plan.fill(text["board"], last=last))}", ore)',
                           "Leaderboard Computer Players(disabled)", f'Center View("shop{p[-1]}")',
                           say("intro", gas=d["start_gas"], last=last), show(news(0))], keep=False))

    lifts = [b for b in land.LIFT if b in {n for n, *_ in land.layout(d)}]
    cheap = min(c["price"] for c in d["cost"].values())
    overlords = d["room"]["zerg"] // 8
    for p in people:
        i = p[-1]
        me, mine = [p], f'Bring({ME}, "Men", "field{i}", At least, 1)'
        none = f'Bring({ME}, "Men", "field{i}", At most, 0)'
        go = f'Bring({ME}, "{STARTER}", "go{i}", At least, 1)'
        home = f'Move Unit({ME}, "{STARTER}", All, "go{i}", "wait{i}")'
        clear = f'Bring("{FOE}", "Any unit", "field{i}", At most, 0)'
        # 산 유닛은 싸움터로 간다
        out.append(trig(me, ["Always()"], [f'Move Unit({ME}, "{g}", All, "shop{i}", "muster{i}")' for g in goods]))
        # 띄운 건물과 멋대로 나간 오버로드는 제자리로
        for b in lifts:
            out.append(trig(me, [f'Bring({ME}, "{b}", "shop{i}", At most, 0)'], [f'Move Unit({ME}, "{b}", All, "Anywhere", "shop{i}")']))
        if overlords:
            out.append(trig(me, [f'Bring({ME}, "{OVERLORD}", "nest{i}", At most, {overlords - 1})'],
                            [f'Move Unit({ME}, "{OVERLORD}", All, "Anywhere", "nest{i}")']))
        # 출전 전에는 앞쪽으로 못 넘어간다
        out.append(trig(me, [phase(SHOP), f'Bring({ME}, "Men", "front{i}", At least, 1)'], [say("no_cross")], keep=False))
        out.append(trig(me, [phase(SHOP)], [f'Move Unit({ME}, "Men", All, "front{i}", "muster{i}")',
                                             f'Kill Unit At Location("{FOE}", "Any unit", All, "field{i}")']))
        # 적을 만든다. SPAWN 은 한 바퀴만 간다
        for n, r in enumerate(rounds):
            out.append(trig(me, [phase(SPAWN), ore(n + 1)],
                            [f'Create Unit("{FOE}", "{name[f["unit"]]}", {f["count"]}, "foe{i}")' for f in r["foes"]]))
        out.append(trig(me, [var("phase", "At least", SPAWN), var("phase", "At most", FIGHT - 1)], [put("phase", "Add", 1)]))
        # 다 깬 사람은 기다린다. 한 사람이 Victory 를 받으면 게임이 남은 사람을 모두 지게 하므로, 싸우는 사람이 없을 때 함께 이긴다.
        # 남은 사람 수는 P8 이 지난 바퀴 끝에 센 것이라 '다 잡았다' 보다 앞에 있어야 한다
        out.append(trig(me, [phase(DONE), var("tick", "At least", 1, FOE)], [say("wait")], keep=False))
        out.append(trig(me, [phase(DONE), var("tick", "Exactly", 0, FOE)], ["Victory()"], keep=False))
        # 다 잡았다. 같은 바퀴에 우리도 다 죽었으면 깬 것으로 친다
        out.append(trig(me, [phase(FIGHT), clear, ore(last)], [say("won", last=last), put("phase", "Set To", DONE)], keep=False))
        for n, r in enumerate(rounds[:-1]):
            out.append(trig(me, [phase(FIGHT), clear, ore(n + 1)],
                            [f'Set Resources({ME}, Add, {r["gas"]}, gas)', put("phase", "Set To", PAID), f'Play WAV("{SOUND}", 1900)',
                             say("cleared", gas=r["gas"], number=n + 1, last=last), show(news(n + 1)), goal(n + 1)]
                            + ([f'Create Unit({ME}, "{TOKEN}", 1, "vault{i}")', say("pass_got")] if opt else [])))
        out.append(trig(me, [phase(PAID)], [f"Set Resources({ME}, Add, 1, ore)", put("phase", "Set To", SHOP), put("tick", "Set To", 0)]))
        # 전멸. 잠깐 틈을 줘서, 남겨 둔 가스로 급히 뽑은 유닛이 닿을 수 있게 한다
        out.append(trig(me, [phase(FIGHT), mine], [put("tick", "Set To", 0)]))
        out.append(trig(me, [phase(FIGHT), none, var("tick", "Exactly", 0)], [say("empty")]))
        out.append(trig(me, [phase(FIGHT), none], [put("tick", "Add", 1)]))
        out.append(trig(me, [phase(FIGHT), var("tick", "At least", 4)], [say("lost"), "Defeat()"], keep=False))
        # 유닛도 가스도 없으면 기다려도 소용없다. 만드는 중인 것까지 없을 때만 진다
        out.append(trig(me, [phase(SHOP), mine], [put("tick", "Set To", 0)]))
        out.append(trig(me, [phase(SHOP), f"Accumulate({ME}, At least, {cheap}, gas)"], [put("tick", "Set To", 0)]))
        out.append(trig(me, [phase(SHOP), none, f"Accumulate({ME}, At most, {cheap - 1}, gas)", f'Command({ME}, "Zerg Egg", At most, 0)']
                        + [f'Command({ME}, "{g}", At most, 0)' for g in goods], [put("tick", "Add", 1)]))
        out.append(trig(me, [phase(SHOP), var("tick", "At least", 8)], [say("broke"), "Defeat()"], keep=False))
        # 출전. 맨 뒤에 있어야 적이 다음 바퀴에 나온다
        out.append(trig(me, [phase(SHOP), go, none], [home, say("no_army")]))
        out.append(trig(me, [phase(SHOP), go, mine], [put("phase", "Set To", SPAWN), put("tick", "Set To", 0), f'Center View("muster{i}")']))
        out.append(trig(me, [go], [home]))
        if opt:
            for kind, act in (("heal", [f'Modify Unit Hit Points({ME}, "Men", 100, 0, "field{i}")',
                                        f'Modify Unit Shield Points({ME}, "Men", 100, 0, "field{i}")', say("healed", heal=opt["heal"])]),
                              ("hire", [f'Create Unit({ME}, "{name[opt["unit"]]}", 1, "muster{i}")',
                                        say("hired", hire=opt["hire"], name=d["units"][opt["unit"]]["name"])])):
                on, back = f'Bring({ME}, "{STARTER}", "{kind}{i}", At least, 1)', f'Move Unit({ME}, "{STARTER}", All, "{kind}{i}", "wait{i}")'
                out.append(trig(me, [on, f'Bring({ME}, "{TOKEN}", "vault{i}", At most, {opt[kind] - 1})'],
                                [back, say("pass_short", heal=opt["heal"], hire=opt["hire"])]))
                out.append(trig(me, [on], [f'Remove Unit At Location({ME}, "{TOKEN}", {opt[kind]}, "vault{i}")', back] + act))

    # 적 쪽. 세 바퀴마다 우리 유닛이 있는 곳으로 순찰시킨다. 순찰이라 가는 길에 만나는 것을 문다
    out.append(trig([FOE], ["Always()"], [put("beat", "Add", 1)]))
    for p in people:
        i = p[-1]
        out.append(trig([FOE], [var("beat", "At least", 3), f'Bring("{FOE}", "Men", "field{i}", At least, 1)', f'Bring("{p}", "Men", "field{i}", At least, 1)'],
                        [f'Move Location("{p}", "Men", "field{i}", "hunt{i}")', f'Order("{FOE}", "Men", "field{i}", "hunt{i}", patrol)']))
        # 진 사람, 나간 사람, 처음부터 없는 사람의 자리를 치운다. 출전 시민은 사람마다 늘 하나 있다
        out.append(trig([FOE], [f'Command("{p}", "{STARTER}", At most, 0)'],
                        [f'Remove Unit At Location("{FOE}", "Any unit", All, "field{i}")', f'Remove Unit At Location("Player 12", "Men", All, "field{i}")']))
    out.append(trig([FOE], [var("beat", "At least", 3)], [put("beat", "Set To", 0)]))
    # 아직 싸우는 사람 수. 없는 사람과 나간 사람의 칸은 옛 값일 수 있어 출전 시민이 있는지 먼저 본다. 시민은 자리에 있는 사람만 센다
    out.append(trig([FOE], ["Always()"], [put("tick", "Set To", 0)]))
    for p in people:
        out.append(trig([FOE], [f'Command("{p}", "{STARTER}", At least, 1)', var("phase", "At most", DONE - 1, p)], [put("tick", "Add", 1)]))
    return scmap.TRIGGER_SEP.join(out + [fill_extra(t, d, s) for t in extra])


def fill_extra(text: str, d: dict, s: dict) -> str:
    """얹는 트리거 글의 {{이름}} 을 이 맵의 값으로 바꾼다. 이름은 NOTES 의 '더 얹을 때' 에 있다."""
    known = dict(s, foe=FOE, starter=STARTER, SHOP=SHOP, FIGHT=FIGHT, DONE=DONE, last=len(d["rounds"]),
                 people=",".join(f'"Player {i}"' for i in range(1, d["players"] + 1)))
    known.update({"unit:" + k: u["unit"] for k, u in d["units"].items()})

    def swap(m):
        if m[1] not in known:
            raise ValueError(f"얹는 트리거에 모르는 자리표가 있습니다: {m[0]} (쓸 수 있는 것: {', '.join(known)})")
        return str(known[m[1]])
    return re.sub(r"\{\{([^{}]+)\}\}", swap, text.strip())


def briefing(d: dict) -> str:
    who, last = 'Briefing("All players"){\n', len(d["rounds"])
    out = [f'{who}\tMission Objectives("{esc(plan.fill(d["text"]["goal"], last=last))}");\n}}']
    body = [f'\tShow Portrait("{d["units"][next(iter(d["cost"]))]["unit"]}", 0);\n']
    for line in d["text"]["briefing"]:
        line = plan.fill(line, last=last, gas=d["start_gas"])
        ms = 3000 + 90 * len(line)
        body.append(f'\tText Message("{esc(line)}", {ms});\n\tWait({ms + 500});\n')
    return scmap.TRIGGER_SEP.join(out + [who + "".join(body) + "}"])


# --- 자리와 유닛 ---

def places(d: dict) -> dict[str, tuple]:
    """로케이션 이름 -> 픽셀 네모."""
    L, out = d["land"], {}
    px = lambda at, b: tuple(round(v * 32) for v in (at[0] + b[0], at[1] + b[1], at[0] + b[0] + b[2], at[1] + b[1] + b[3]))
    for i, (seat, shop) in enumerate(zip(L["seats"], L["shops"]), 1):
        out[f"field{i}"] = px(seat, (0, 0, *L["seat"]["size"]))
        for k in ("muster", "front", "foe"):
            out[f"{k}{i}"] = px(seat, L["seat"][k])
        x, y, w, h = L["seat"]["muster"]
        out[f"hunt{i}"] = px(seat, (x + w / 2 - 1, y + h / 2 - 1, 2, 2))
        S = L["shop"]
        out[f"shop{i}"] = px(shop, (0, 0, *S["size"]))
        x, y = S["overlords"]
        out[f"nest{i}"] = px(shop, (x - 1, y - 1, 2, 2))
        for k in ("go", "wait", "heal", "hire"):
            if k in S and (k in ("go", "wait") or d["options"].get("passes")):
                x, y = S[k]
                out[f"{k}{i}"] = px(shop, (x - 1.5, y - 1, 3, 2) if k != "wait" else (x - 1, y - 1, 2, 2))
        if d["options"].get("passes"):
            x, y = S["vault"]
            out[f"vault{i}"] = px(shop, (x - 3, y - 2, 6, 4))
    return out


def placed(d: dict) -> list[tuple[str, int, int, int, bool]]:
    """처음부터 놓는 유닛 (이름, 픽셀 x, y, 주인, 무적)."""
    out, L = [], d["land"]
    add = lambda name, x, y, who, safe=True: out.append((name, round(x * 32), round(y * 32), who, safe))
    for p, ((sx, sy), (ox, oy)) in enumerate(zip(L["seats"], L["shops"]), 1):
        S, seat = L["shop"], L["seat"]
        for name, x, y, w, h in land.layout(d):
            many = d["room"]["terran"] // 8 if name == "Terran Supply Depot" else d["room"]["protoss"] // 8 if name == "Protoss Pylon" else 1
            for _ in range(many):                    # 인구 건물은 필요한 만큼 한자리에 겹쳐 놓는다
                add(name, ox + x + w / 2, oy + y + h / 2, p)
        for _ in range(d["room"]["zerg"] // 8):
            add(OVERLORD, ox + S["overlords"][0], oy + S["overlords"][1], p)
        add(STARTER, ox + S["wait"][0], oy + S["wait"][1], p)
        for k in ("go", *(("heal", "hire") if d["options"].get("passes") else ())):
            add(BEACONS[k], ox + S[k][0], oy + S[k][1], p)
        if d["options"].get("passes"):               # 무엇을 하는 비콘인지 옆에 견본을 세운다
            add("Terran Medic" if "Terran Medic" not in d["_ids"] else "Protoss Shield Battery", ox + S["heal"][0], oy + S["heal"][1] - 3, 12)
            add(d["units"][d["options"]["passes"]["unit"]]["unit"], ox + S["hire"][0], oy + S["hire"][1] - 3, 12)
        add("Start Location", ox + S["wait"][0], oy + S["wait"][1], p, False)
        for piece, at in ((seat["size"], (sx, sy)), (S["size"], (ox, oy))):
            for y in range(4, piece[1] + 3, 9):
                for x in range(5, piece[0] + 4, 11):
                    add("Map Revealer", at[0] + min(x, piece[0] - 1), at[1] + min(y, piece[1] - 1), p, False)
    x, y = L["seats"][0]
    f = L["seat"]["foe"]
    add("Start Location", x + f[0] + f[2] / 2, y + f[1] + f[3] / 2, 8, False)
    return out


# --- 능력치와 단추 ---

FIELDS = {"hp": 228, "shields": 228 * 5, "armor": 228 * 7, "build_time": 228 * 8, "minerals": 228 * 10, "gas": 228 * 12}
GUNS = 228 * 16


def definitions(d: dict) -> dict[int, dict]:
    """유닛 번호 -> 맵에 적을 값. 이름을 짓는 것은 모두 기본값을 끄므로 빠짐없이 적는다."""
    out = {}
    for key, u in d["units"].items():
        row = army.stats()[u["unit"]]
        c = d["cost"].get(key)
        value = {"hp": u["hp"], "shields": u["shields"], "armor": u["armor"], "build_time": 15 if c else row["build_time"],
                 "minerals": 0 if c else row["minerals"], "gas": c["price"] if c else row["gas"], "name": u["name"], "guns": {}}
        for kind, g in army.guns(u["unit"]).items():
            value["guns"][g[f"{kind}_weapon"]] = u[f"{kind}_damage"]
        out[row["id"]] = value
        if "siege" in u:
            far = army.by_id(army.SIEGE + 1)
            out[army.SIEGE] = dict(value, guns={far["ground_weapon"]: u["siege"]})
    row = army.stats()
    label = {STARTER: d["text"]["starter"], **{BEACONS[k]: v for k, v in d["text"]["beacons"].items()}}     # 고르면 이름이 보인다
    if d["options"].get("passes"):
        label[TOKEN] = d["text"]["token"]
    for name, shown in label.items():
        r = row[name]
        out[r["id"]] = {**{k: r[k] for k in ("hp", "shields", "armor", "build_time", "minerals", "gas")}, "name": shown, "guns": {}}
    return out


def buttons(d: dict) -> tuple[set, dict, set, dict]:
    """(살 수 있는 유닛, 사는 강화, 처음부터 끝난 기술, 처음부터 끝난 업그레이드의 단계)."""
    names = [d["units"][k]["unit"] for k in d["cost"]]
    made = {army.stats()[n]["id"] for n in names}
    techs = {t for n in names for t in army.GOODS[n]["tech"]}
    done = {u: 1 for n in names for u in army.GOODS[n]["upgrade"]}
    return made, d["lines"], techs, done


def fill_tables(table: dict, d: dict) -> None:
    unix = table["UNIx"]
    word = lambda body, at, v: struct.pack_into("<H", body, at, v)
    for n, v in definitions(d).items():
        unix[n] = 0
        struct.pack_into("<I", unix, FIELDS["hp"] + n * 4, v["hp"] * 256)
        unix[FIELDS["armor"] + n] = v["armor"]
        for k in ("shields", "build_time", "minerals", "gas"):
            word(unix, FIELDS[k] + n * 2, v[k])
        for gun, (damage, bonus) in v["guns"].items():
            word(unix, GUNS + gun * 2, damage)
            word(unix, GUNS + 260 + gun * 2, bonus)
    made, lines, techs, done = buttons(d)
    humans = range(d["players"])
    puni = table["PUNI"]
    puni[:] = bytes(228 * 25)
    for p in humans:
        for n in made:
            puni[p * 228 + n] = 1
    upgx, pupx, ptex = table["UPGx"], table["PUPx"], table["PTEx"]
    pupx[:] = bytes(len(pupx))
    ptex[:] = bytes(len(ptex))
    for line, up in lines.items():
        upgx[line] = 0
        for column, value in enumerate((0, 0, up["price"], up["more"], 15, 0)):
            word(upgx, 62 + column * 122 + line * 2, value)
    for p in humans:
        for line, up in lines.items():
            pupx[p * 61 + line] = up["max"]
        for line, level in done.items():
            pupx[p * 61 + line] = pupx[732 + p * 61 + line] = level
        for t in techs:
            ptex[p * 44 + t] = ptex[528 + p * 44 + t] = 1


def sections(blob: bytes) -> list:
    out, at = [], 0
    while at + 8 <= len(blob):
        size = struct.unpack_from("<i", blob, at + 4)[0]
        out.append([blob[at:at + 4].decode("latin1"), bytearray(blob[at + 8:at + 8 + size])])
        at += 8 + size
    return out


def differences(path: str, d: dict) -> list[str]:
    """저장한 맵을 다시 읽어 설계의 칸과 견준다."""
    t, out = compare_maps.load(path), []
    unix, word = t["UNIx"], lambda b, at: struct.unpack_from("<H", b, at)[0]

    def same(what, want, got):
        if want != got:
            out.append(f"{what}: 설계 {want}, 맵 {got}")
    for key, u in d["units"].items():
        n = army.stats()[u["unit"]]["id"]
        same(f"{key} 기본값", 0, unix[n])
        same(f"{key} 체력·실드·방어력", (u["hp"], u["shields"], u["armor"]),
             (struct.unpack_from("<I", unix, 228 + n * 4)[0] / 256, word(unix, 1140 + n * 2), unix[1596 + n]))
        for kind, g in army.guns(u["unit"]).items():
            at = GUNS + g[f"{kind}_weapon"] * 2
            same(f"{key} 피해", tuple(u[f"{kind}_damage"]), (word(unix, at), word(unix, at + 260)))
        if key in d["cost"]:
            same(f"{key} 값", (0, d["cost"][key]["price"]), (word(unix, 2280 + n * 2), word(unix, 2736 + n * 2)))
    for p in range(d["players"]):
        same(f"{p + 1}번 사람이 뽑는 유닛", {army.stats()[d["units"][k]["unit"]]["id"] for k in d["cost"]},
             {n for n in range(228) if t["PUNI"][p * 228 + n]})
        for line, up in d["lines"].items():
            same(f"강화 {line} 끝 단계", up["max"], t["PUPx"][p * 61 + line])
    for line, up in d["lines"].items():
        same(f"강화 {line} 값", (0, up["price"], up["more"]), (upx := t["UPGx"], (upx[line], word(upx, 62 + 244 + line * 2), word(upx, 62 + 366 + line * 2)))[1])
    made: collections.Counter = collections.Counter()
    for at in range(0, len(t["TRIG"]) - 2399, 2400):
        for k in range(64):
            act = t["TRIG"][at + 320 + k * 32:at + 352 + k * 32]
            if act[26] == 44 and struct.unpack_from("<I", act, 16)[0] == 7:
                made[struct.unpack_from("<H", act, 24)[0], act[27]] += 1
    want: collections.Counter = collections.Counter()
    for r in d["rounds"]:
        for f in r["foes"]:
            want[army.stats()[d["units"][f["unit"]]["unit"]]["id"], f["count"]] += d["players"]
    same("나오는 적", want, made)
    return out


# --- 만들기 ---

@contextlib.contextmanager
def fixed(seed: int):
    """같은 설계는 늘 같은 땅이 되게 한다."""
    old = os.environ.get("SPLASH_SEED")
    os.environ["SPLASH_SEED"] = str(seed)
    try:
        yield
    finally:
        os.environ.pop("SPLASH_SEED", None)
        if old is not None:
            os.environ["SPLASH_SEED"] = old


def draw(d: dict, path: str) -> tuple[scmap.Cli, list[str], dict]:
    """땅을 그리고 잰다. (맵, 잘못, 숫자)"""
    L = d["land"]
    with fixed(L["seed"]):
        cli = scmap.new_map(path, *L["size"], land.TILESETS[L["tileset"]][0], L["base"], melee=False)
        land.paint(d, cli)
        land.dress(d, cli)
        bad, note = land.survey(d, cli)
    return cli, bad, note


def faults(d: dict) -> dict:
    """땅을 그리거나 싸워 보지 않고 알 수 있는 잘못 모두."""
    why = plan.rules(d)
    why["land"] = land.faults(d)
    if not why["land"]:
        why["land.shop"] = land.shop_faults(d)
    why["text"] = plan.words(d)
    why["예시와 닮은 곳"] = plan.fresh(d)
    return {k: v for k, v in why.items() if v}


def more_places(rows: list[str], d: dict) -> dict:
    """--extra-location 이름=x,y,너비,높이 (타일)"""
    out, ours = {}, places(d)
    for row in rows:
        m = re.fullmatch(r"(.+)=(\d+),(\d+),(\d+),(\d+)", row)
        if not m or m[1] in ours:
            raise ValueError(f"--extra-location 은 이름=x,y,너비,높이 (타일) 이고 레시피가 쓰는 이름은 못 씁니다: {row}")
        x, y, w, h = map(int, m.groups()[1:])
        if not (w and h and x + w <= d["land"]["size"][0] and y + h <= d["land"]["size"][1]):
            raise ValueError(f"로케이션이 맵 밖으로 나갑니다: {row}")
        out[m[1]] = tuple(v * 32 for v in (x, y, x + w, y + h))
    return out


def more_units(rows: list[str], d: dict) -> list[tuple]:
    """--extra-unit 유닛@x,y,주인 (타일, 주인은 1~6 이나 12)"""
    out = []
    for row in rows:
        m = re.fullmatch(r"(.+)@(\d+),(\d+),(\d+)", row)
        if not m or m[1] not in army.stats() or not (int(m[4]) == 12 or 1 <= int(m[4]) <= d["players"]):
            raise ValueError(f"--extra-unit 은 유닛@x,y,주인 이고 주인은 사람 번호나 12(중립)입니다. 적을 미리 놓으면 라운드가 안 끝납니다: {row}")
        out.append((m[1], int(m[2]) * 32 + 16, int(m[3]) * 32 + 16, int(m[4]), True))
    return out


def build(d: dict, out: str, extra: list[str] = (), spots: dict | None = None, units_more: list = ()) -> dict:
    """검사를 거친 설계로 맵을 만든다. 난이도는 부르는 쪽이 먼저 잰다."""
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    why = faults(d)
    if why:
        raise plan.Rejected(why)
    d["_ids"] = {u["unit"] for u in d["units"].values()}
    work, chk = out + ".making.scx", out + ".making.chk"
    n, last = d["players"], len(d["rounds"])
    try:
        cli, bad, note = draw(d, work)
        if bad:
            raise plan.Rejected({"land": bad})
        cli.set_map_name(plan.fill(d["text"]["title"]), plan.fill(d["text"]["description"], last=last).replace("\n", "\r\n"))
        scmap.setup_usemap_players(cli, n, [8], "terran", "zerg")
        for f, key in ((1, "players"), (2, "foes")):
            cli.edit("force", "set", work, str(f), "--name", d["text"]["forces"][key], "--random-allies", "off")
        for name, box in {**places(d), **(spots or {})}.items():
            cli.edit("location", "add", work, *map(str, box), "--name", name)
        cli.edit("unitdef", "sync-weapons", work, cli.install)
        for number, v in definitions(d).items():
            cli.edit("unitdef", "set", work, str(number), "--name", v["name"])
        cli.run("chk", work, chk)
        with open(chk, "rb") as f:
            parts = sections(f.read())
        table = dict((name, body) for name, body in parts)
        fill_tables(table, d)
        ids, units = army.stats(), placed(d) + list(units_more)
        table["UNIT"][:] = b"".join(
            struct.pack("<IHHHHHHBBBBIHHII", k + 1, x, y, ids[u]["id"], 0, 16 if safe else 0, 3 if u == "Start Location" else 7, who - 1,
                        100, 100, 100, 0, 0, 16 if safe else 0, 0, 0)
            for k, (u, x, y, who, safe) in enumerate(units))
        with open(chk, "wb") as f:
            for name, body in parts:
                f.write(name.encode("latin1") + struct.pack("<i", len(body)) + body)
        os.unlink(work)
        cli.run("roundtrip", chk, work)
        extras = set(land.addons(d).items())
        for k, (u, x, y, who, _) in enumerate(units):       # 애드온은 본 건물에 이어야 쓸 수 있다
            for main_, more in extras:
                if u == main_ and units[k + 1][0] == more:
                    cli.edit("unit", "link", work, str(k), str(k + 1), "--addon")
        cli.apply_triggers(triggers(d, extra))
        cli.apply_briefing(briefing(d))
        moved = spawn_spots.nudge(work)
        wrong = differences(work, d)
        if wrong:
            raise plan.Rejected({"저장한 맵이 설계와 다릅니다": wrong})
        os.replace(work, out)
        return dict(note, moved=moved)
    finally:
        for path in (work, chk):
            if os.path.exists(path):
                os.unlink(path)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일 (.json)")
    ap.add_argument("--check", action="store_true", help="맵을 만들지 않고 잰다")
    ap.add_argument("--quick", action="store_true", help="--check 에서 모의를 빼고 글, 숫자, 땅의 칸만 본다")
    ap.add_argument("--rough", action="store_true", help="--check 에서 대표 방식 셋만 적은 판으로 재 본다. 수치를 맞춰 갈 때 쓴다")
    ap.add_argument("--tune", action="store_true", help="--check 에서 가스를 0.85~1.18배로 바꿔 가며 난이도가 어떻게 달라지는지 보여 준다")
    ap.add_argument("--trace", type=int, metavar="씨앗", help="잘 고르는 사람 한 판을 라운드마다 무엇을 샀는지 보여 준다")
    ap.add_argument("--land", metavar="맵", help="땅만 그린 맵을 남긴다. 거절되는 땅도 눈으로 볼 수 있다")
    ap.add_argument("--extra-triggers", action="append", default=[], metavar="파일", help="레시피 트리거 뒤에 붙일 트리거 글")
    ap.add_argument("--extra-location", action="append", default=[], metavar="이름=x,y,너비,높이", help="더 쓸 자리 (타일)")
    ap.add_argument("--extra-unit", action="append", default=[], metavar="유닛@x,y,주인", help="처음부터 더 놓을 유닛 (타일)")
    args = ap.parse_args(argv)
    if not args.design:
        print(ORDER, file=sys.stderr)
        return 2
    if bool(args.out) + args.check + bool(args.land) + (args.trace is not None) != 1:
        ap.error("만들 맵, --check, --land, --trace 가운데 하나만 주세요")
    try:
        d = plan.load(args.design)
        if args.land:
            why = land.faults(d)
            if why:
                raise plan.Rejected({"land": why})
            cli, bad, note = draw(d, args.land)
            cli.set_map_name("땅만 그린 것 (할 수 없습니다)", "땅을 보려고 남긴 맵입니다.")
            print(f"땅만 그렸습니다: {args.land}\n싸움터 {note['area']:.0f}칸, 바닥 " + ", ".join(f"{k} {n}" for k, n in note["kinds"]))
            bad += land.shop_faults(d)
            if bad:
                raise plan.Rejected({"land": bad})
            return 0
        why = faults(d)
        if why:
            raise plan.Rejected(why)
        if args.quick:
            print("글, 숫자, 땅의 칸은 걸리는 것이 없습니다. 난이도는 --check 로, 땅은 --land 로 보세요.")
            return 0
        if args.trace is not None:
            rows: list = []
            campaign.play(d, seed=args.trace, trace=rows)
            shown = lambda w: d["units"][w[1]]["name"] if w[0] == "good" else "강화 '" + d["lines"][w[1]]["name"] + "'"
            for n, bought, before, after, seconds, gas in rows:
                what = ", ".join(f"{k} {c}" for k, c in collections.Counter(map(shown, bought)).items()) or "안 삼"
                print(f"{n:2}라운드  {what}\n            {before}기로 나가 " + (f"{after}기 남음" if after else "졌다") + f", {seconds:.0f}초, 남은 가스 {gas}")
            return 0
        extra, spots, units_more = [], more_places(args.extra_location, d), more_units(args.extra_unit, d)
        for path in args.extra_triggers:
            with open(path, encoding="utf-8") as f:
                extra.append(f.read())
        if args.tune:
            print(campaign.tune(d))
            return 0
        if args.rough:
            names = [k for k in campaign.ways(d) if k in ("잘 고름, 보통", "잘 고름, 어택땅") or k.endswith("잃음")]
            print(campaign.table(d, campaign.survey(d, 12, only=names, again=0)))
            return 0
        got = campaign.survey(d)
        print(campaign.table(d, got))
        why = campaign.problems(d, got)
        if why:
            raise plan.Rejected({"난이도와 고르는 재미": why})
        print("걸리는 것이 없습니다.")
        if args.out:
            note = build(d, args.out, extra, spots, units_more)
            print(f"만들었습니다: {args.out}  (싸움터 {note['area']:.0f}칸)")
            for line in note["moved"]:
                print("  자리 옮김:", line)
    except (ValueError, KeyError, OSError, scmap.CliError) as e:
        print(f"실패: {e!r}" if isinstance(e, KeyError) else f"실패: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
