"""설계를 맵으로 조립한다. 검사를 하나라도 못 넘으면 맵을 내보내지 않는다."""
from __future__ import annotations

import os
import re
import struct
import sys

import balance
import core
import items
import land
from design import BOX, FPS, CliError, Design, REACH, SIEGED, SKILLS, STIM, LINES, read, refuse, scmap

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts"))
import fix_names     # noqa: E402


def build(des: Design, path: str, triggers_files=(), extra_maps=(), runs=12, quiet=False, keep=False):
    """runs: 난이도를 재는 판 수. 0 이면 재지 않는다(같은 설계를 이미 잰 테스트에서만 쓴다).
    keep: 거절돼도 칠한 땅을 볼 수 있게 이름에 '불합격' 을 붙여 남긴다."""
    say, bad = (lambda *a: None) if quiet else print, []
    if runs:
        tab, got = balance.measure(des, runs)
        bad = balance.judge(des, tab, got)
        top = max(v[0] for k, v in got.items() if k.startswith("계열 "))
        say(f"난이도(모의 {runs}판): 잘하는 사람 {top:.0%}, 대충 하는 사람 {got['계열만 맞춰 대충 함'][0]:.0%}")
    size, tmp = des.land["size"], f"{path}.{os.getpid()}" + os.path.splitext(path)[1]
    try:
        cli = scmap.new_map(tmp, *size, des.land["tileset"], terrain=des.land["base"], melee=False)
        land.paint(des, cli)
        if not bad or keep:
            land.dress(des, cli)
        faults, note = land.survey(des, cli)               # 난이도가 틀려도 땅까지 재서 한 번에 알린다
        bad += faults
        if bad:
            if keep:
                look = "-불합격".join(os.path.splitext(path))
                os.replace(tmp, look)
                raise CliError(f"{refuse(bad)}\n땅만 칠한 맵을 {look} 에 남겼습니다. 눈으로 볼 때만 쓰고 놀이에는 쓰지 마세요")
            raise CliError(refuse(bad))
        say(f"땅: 길 한 바퀴 {note['loop']:.0f}칸, 설 자리 {note['seats']}곳, 지형 {note['kinds']}종")
        furnish(des, cli)
        extra = [read(p) for p in extra_maps]
        add_things(des, cli, extra)
        text = core.triggers(des) + [add_triggers(des, p) for p in triggers_files]
        cli.apply_triggers(scmap.TRIGGER_SEP.join(text))
        lines = [des.plain(s, **des.common()) for s in des.texts["briefing"]]
        if des.due():
            lines.append(des.plain(des.option_say("boss_deadline", "goal", rounds=des.due_rounds())))
        cli.apply_briefing(scmap.briefing_text(lines, des.plain(next((s for s in des.texts["goal"] if "{limit}" in s), des.texts["goal"][0]), **des.common()),
                                               portraits=[(next(iter(des.shop.values()))["unit"], 0)]))
        cli.edit("unitdef", "sync-weapons", cli.path, cli.install)
        tables(des, cli)
        fix_names.apply(cli.path)     # 지은 이름이 게임에 나오게 한다. 능력치와 무기 피해는 그대로다
        if not cli.roundtrip():
            raise CliError("저장본을 다시 열어 저장하니 달라졌습니다. 맵을 내보내지 않습니다")
        if bad := compare(des, cli, text):
            raise CliError("설계와 저장한 맵의 수치가 다릅니다. 맵을 내보내지 않습니다.\n" + "\n".join(f"  - {b}" for b in bad))
        say(f"저장한 맵을 다시 읽어 견줌: 적 {len(des.foes)}종, 무기 {len(des.weapons())}개, 트리거 {len(text)}개의 수치가 설계와 같음")
        os.replace(tmp, path)
        cli.path = path
        return cli
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


# --- 놓기 --------------------------------------------------------------

def furnish(des, cli):
    path, spots = cli.path, land.places(des)
    scmap.setup_usemap_players(cli, des.people, [8], "terran", "zerg")
    for i, key in enumerate(("team", "enemy"), 1):
        cli.edit("force", "set", path, str(i), "--name", des.say(key), "--random-allies", "off")
    cli.set_map_name(des.say("title"), des.say("description"))
    px = lambda v: str(round(v * 32))
    put = lambda unit, xy, owner: cli.edit("unit", "place", path, unit, px(xy[0]), px(xy[1]), "--owner", str(owner))
    for key, rect in spots.items():
        cli.edit("location", "add", path, *map(px, rect), "--name", key)

    s = des.land["shop"]
    dx, dy = s.get("sample", (0, -2))
    for c, copy in enumerate(des.land["shops"], 1):
        for k, p in enumerate(copy["people"]):                    # 여럿이 한 상점을 쓰면 나란히 세운다
            shift = (k % 4 - min(3, len(copy["people"]) - 1) / 2, k // 4)
            put("Start Location", land.shop_xy(des, c, *s["home"]), p)
            for role, key in (("runner", "home"), ("broker", "desk"))[:1 + ("broker" in des.crew)]:
                put(des.crew[role], land.shop_xy(des, c, s[key][0] + shift[0], s[key][1] + shift[1]), p)
            for xy in s["reveal"]:
                put("Map Revealer", land.shop_xy(des, c, *xy), p)
        pads = [("shop", d["unit"], xy) for d, xy in zip(des.shop.values(), s["pads"]["shop"])]
        pads += [("trade", des.heroes[t["hero"]]["unit"], xy) if "hero" in t else ("cash", None, xy)
                 for t, xy in zip(des.trade, s["pads"].get("trade", []))]
        pads += [("vendor", des.crew[v["ticket"]], xy) for v, xy in zip(des.vendor, s["pads"].get("vendor", []))]
        for kind, sample, (x, y) in pads:
            put(des.beacons[kind], land.shop_xy(des, c, x, y), 12)
            if sample:
                put(sample, land.shop_xy(des, c, x + dx, y + dy), 12)     # 견본
    for p in range(1, des.people + 1):
        for xy in des.land["arena"]["reveal"]:
            put("Map Revealer", land.arena_xy(des, p, *xy), p)
        for b, (l, t, r, b_) in land.yard(des, p):
            put(b, ((l + r) / 2, (t + b_) / 2), p)
    put("Start Location", land.arena_xy(des, 1, *des.land["arena"]["way"][0]), 8)

    def define(unit, name, hp=None, armor=None):
        st = des.stats[unit]
        cli.edit("unitdef", "set", path, unit, "--default", "off", "--hp", str(hp or max(1, st["hp"])),
                 "--shields", str(0 if hp else st["shields"]), "--armor", str(st["armor"] if armor is None else armor),
                 "--build-time", str(st["build_time"]), "--minerals", str(st["minerals"]), "--gas", str(st["gas"]),
                 *(["--name", name] if name else []))
    for role, unit in des.crew.items():
        define(unit, des.tag(role))
    for role, d in des.guns.items():
        # 스팀팩은 체력을 10씩 쓴다. 무적이라 체력이 줄 일이 달리 없으니 체력이 곧 쓸 수 있는 횟수다
        define(d["unit"], des.tag(role), des.rules["stim_uses"] * 10 + 10 if SKILLS.get(d["unit"]) == STIM else None)
        for unit in (d["unit"], SIEGED.get(d["unit"])):
            if unit != d["unit"] and unit:
                define(unit, des.tag(role))
            if unit and des.stats[unit]["subunit1"] < 228:          # 포탑 유닛의 무기는 포탑 쪽 설정을 따른다
                define(des.by_id[des.stats[unit]["subunit1"]]["name"], None)
    for role, f in des.foes.items():
        define(f["unit"], des.name(role), f["hp"], f.get("armor", 0))
    named = des.texts["names"]
    for unit, key in [(b, f"pad_{k}") for k, b in des.beacons.items()] + [(b, b) for b in [*des.buildings(), *des.around(des.buildings())]]:
        if key in named:
            cli.edit("unitdef", "set", path, unit, "--name", des.name(key))

    items.furnish(des, put, define)

    # 파는 유닛이 쓰는 기술만 연구된 채로 열고 나머지는 닫는다.
    free = {SKILLS[d["unit"]] for d in des.guns.values() if d["unit"] in SKILLS} | items.techs(des)
    for t in range(44):
        on = "all" if t in free else "none"
        cli.edit("tech", "set", path, str(t), "--uses-default", "none", "--available", on, "--researched", on)
    # 업그레이드는 파는 유닛이 쓰는 공격력만 연다.
    top, reach = des.rules["upgrade"]["levels"], {REACH[d["unit"]][0] for d in des.guns.values() if d["unit"] in REACH}
    for n in range(61):
        if n in des.upgrades():
            up = des.up(next(b for b, ups in LINES.items() if n in ups))
            cli.edit("upgrade", "set", path, str(n), "--default-costs", "off", "--minerals", str(up["ore"]), "--mineral-factor", str(up["step"]),
                     "--gas", "0", "--gas-factor", "0", "--time", "15", "--time-factor", "0",
                     "--start-level", str(des.start), "--max-level", str(top))
        else:
            lv = "1" if n in reach else "0"
            cli.edit("upgrade", "set", path, str(n), "--start-level", lv, "--max-level", lv)


def tables(des, cli):
    """CLI 에 명령이 없는 칸을 고친다: 무기 피해와 강화 폭(UNIx·UNIS), 생산 금지(PUNI)."""
    guns = {**des.weapons(), **items.weapons(des)}
    chk = cli.path + ".chk"
    try:
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            raw = bytearray(f.read())
        pos = 0
        while pos + 8 <= len(raw):
            tag, size = struct.unpack_from("<4si", raw, pos)
            count = {b"UNIx": 130, b"UNIS": 100}.get(tag)
            if count:
                base = pos + 8 + 228 * 16                  # 기본값·체력·방패·방어·시간·값·이름 칸 다음
                for w, pair in guns.items():
                    if w < count:
                        struct.pack_into("<H", raw, base + w * 2, pair[0])
                        struct.pack_into("<H", raw, base + (count + w) * 2, pair[1])
            elif tag == b"PUNI":                           # 아무도 아무것도 생산하지 못한다. 트리거로 만드는 것은 막히지 않는다
                raw[pos + 8:pos + 8 + size] = bytes(size)
            pos += 8 + size
        with open(chk, "wb") as f:
            f.write(raw)
        out = cli.path + ".tmp" + os.path.splitext(cli.path)[1]
        cli.run("roundtrip", chk, out)
        os.replace(out, cli.path)
    finally:
        if os.path.exists(chk):
            os.unlink(chk)


# --- 저장한 맵과 견주기 -----------------------------------------------------

def sections(cli):
    """저장한 맵의 CHK 구역. 같은 이름이 여럿이면 게임처럼 나중 것을 쓴다."""
    chk = cli.path + ".chk"
    try:
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            raw = f.read()
    finally:
        if os.path.exists(chk):
            os.unlink(chk)
    out, pos = {}, 0
    while pos + 8 <= len(raw):
        tag, size = struct.unpack_from("<4si", raw, pos)
        out[tag] = raw[pos + 8:pos + 8 + size]
        pos += 8 + size
    return out


def numbers(text):
    """트리거 글에서 따옴표 밖의 수를 차례대로."""
    return [[int(n) for n in re.findall(r"-?\b\d+\b", re.sub(r'"[^"]*"', "", t))] for t in re.split(r"(?m)^\s*(?=Trigger\()", text)[1:]]


def compare(des, cli, text) -> list[str]:
    """저장한 맵을 다시 읽어 설계에 적은 수치와 다른 곳을 낸다. 유닛 능력치는 맵 전체에서 종류마다 하나뿐이라,
    두 곳에서 다르게 적으면 나중 값만 남고 모의와 맵이 달라진다."""
    bad, got = [], sections(cli)
    say = lambda key, want, have: bad.append(f"{key}: 설계는 {want} 인데 저장한 맵에는 {have} 입니다")
    for tag, count in ((b"UNIx", 130), (b"UNIS", 100)):
        if tag not in got:
            continue
        d, n = got[tag], 228
        stock, hp = d[:n], struct.unpack_from(f"<{n}I", d, n)
        shields, armor = struct.unpack_from(f"<{n}H", d, n * 5), d[n * 7:n * 8]
        base = struct.unpack_from(f"<{count}H", d, n * 16)
        bonus = struct.unpack_from(f"<{count}H", d, n * 16 + count * 2)
        for role, f in des.foes.items():
            u = des.stats[f["unit"]]["id"]
            for key, want, have in (("hp", f["hp"], hp[u] / 256), ("armor", f.get("armor", 0), armor[u]), ("shields", 0, shields[u])):
                if stock[u] or want != have:
                    say(f"{role if role == BOX else 'foes.' + role}.{key}", want, "게임 기본값" if stock[u] else have)
        for role, g in des.guns.items():
            part = "shop" if role in des.shop else "heroes"
            if SKILLS.get(g["unit"]) == STIM:
                u, want = des.stats[g["unit"]]["id"], des.rules["stim_uses"] * 10 + 10
                if stock[u] or hp[u] != want * 256:
                    say(f"rules.stim_uses ({part}.{role})", f"체력 {want}", hp[u] / 256)
            for air in (False, True):
                w = des.gun(role, air)
                if not w or w["weapon"] >= count:
                    continue
                want = g.get("air_dps") or g["dps"] if air else g["dps"]
                per, i = w["hits"] * FPS / w["cooldown"], w["weapon"]          # 피해 1 이 초당 얼마인지. 반올림한 몫만큼은 봐준다
                have = (base[i] + des.start * bonus[i]) * per
                if abs(have - want) > per:
                    say(f"{part}.{role}.{'air_dps' if air else 'dps'}", want, round(have, 1))
                step = des.up(des.building(role))["percent"] / 100 * want
                if abs(bonus[i] * per - step) > per:
                    say(f"rules.upgrade.percent ({part}.{role})", f"한 번에 {step:.1f}", round(bonus[i] * per, 1))
        for w, (want, _) in items.weapons(des).items():
            if w < count and base[w] != want:
                say("options.items.kinds.damage", want, base[w])
    d, open_ = got[b"UPGx"], des.upgrades()
    cost = [struct.unpack_from("<61H", d, 62 + 122 * i) for i in range(6)]     # 값, 값이 느는 폭, 가스, 폭, 시간, 폭
    d = got[b"PUPx"]
    top, start, stock = d[61 * 24:61 * 25], d[61 * 25:61 * 26], d[61 * 26:]
    for n in open_:
        up = des.up(next(b for b, ups in LINES.items() if n in ups))
        if (cost[0][n], cost[1][n], cost[2][n]) != (up["ore"], up["step"], 0) or got[b"UPGx"][n]:
            say(f"rules.upgrade.ore, step (업그레이드 {n}번)", (up["ore"], up["step"]), (cost[0][n], cost[1][n]))
        if (start[n], top[n]) != (des.start, up["levels"]):
            say(f"rules.upgrade.levels (업그레이드 {n}번)", (des.start, up["levels"]), (start[n], top[n]))
    for n in range(61):
        for p in range(des.people):
            lo, hi = (start[n], top[n]) if stock[p * 61 + n] else (d[61 * 12 + p * 61 + n], d[p * 61 + n])
            if (hi > lo) != (n in open_):
                say(f"업그레이드 {n}번 ({p + 1}번 사람)", "열림" if n in open_ else "닫힘", f"{lo}~{hi}단계")
    if any(got[b"PUNI"][:228 * 13]):
        bad.append("생산: 모두 막아야 하는데 열린 유닛이 있습니다")
    want, have = numbers(scmap.TRIGGER_SEP.join(text)), numbers(cli.trigger_text())
    if len(want) != len(have):
        say("트리거 수", len(want), len(have))
    wrong = [i for i, (a, b) in enumerate(zip(want, have), 1) if a != b]
    if wrong:
        i = wrong[0]
        say(f"트리거 {len(wrong)}개의 수치(첫째는 {i}번째)", want[i - 1], have[i - 1])
    return bad


# --- 더 얹기 -------------------------------------------------------------

def add_things(des, cli, extra):
    """설계 밖의 로케이션과 유닛. 좌표는 맵 타일이다."""
    taken = set(land.places(des))
    for e in extra:
        for x in e.get("locations", []):
            if x["name"] in taken:
                raise CliError(f"더 얹기: '{x['name']}' 은(는) 이미 쓰는 로케이션 이름입니다")
            taken.add(x["name"])
            cli.edit("location", "add", cli.path, *(str(round(v * 32)) for v in x["box"]), "--name", x["name"])
        for x in e.get("units", []):
            cli.edit("unit", "place", cli.path, unit_of(des, x["unit"]), *(str(round(v * 32)) for v in x["at"]), "--owner", str(x["owner"]))


def unit_of(des, word):
    """'@역할' 이면 그 역할의 유닛 이름."""
    if not word.startswith("@"):
        return word
    role = word[1:]
    if role in des.crew:
        return des.crew[role]
    if role in des.guns or role in des.foes:
        return (des.guns.get(role) or des.foes[role])["unit"]
    raise CliError(f"더 얹기: @{role} 을(를) 모릅니다")


def add_triggers(des, path):
    """사용자 트리거 글. '@round' 같은 칸 이름과 '@역할' 을 실제 유닛 이름으로 바꾼다."""
    with open(path, encoding="utf-8") as f:
        text = f.read().strip()
    slots = core.slots(des)
    text = re.sub(r'"@([\w-]+)"', lambda m: f'"{slots[m[1]] if m[1] in slots else unit_of(des, "@" + m[1])}"', text)
    if re.search(r"Memory|EUD", text):
        if "eud" not in des.data.get("bend", {}) or "EUD" not in des.texts["description"]:
            raise CliError("더 얹기: EUD 는 사용자가 바랄 때만 씁니다. bend.eud 에 사용자가 한 말을 적고, text.description 에 EUD 를 쓴다고 알리세요")
    return text
