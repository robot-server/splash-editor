#!/usr/bin/env python3
"""길을 도는 적을 막는 맵을 설계 파일로 만든다. 무엇을 정하는지는 NOTES.md 에 있다.

    python3 recipe.py --form                             설계에 적을 수 있는 칸과 글
    python3 recipe.py --units                            쓸 수 있는 유닛과 사거리
    python3 recipe.py --design 설계.json --land 땅.scx     땅만 그려 재 본다 (10초쯤)
    python3 recipe.py --design 설계.json --check          맵 없이 땅과 난이도까지 본다 (1분쯤)
    python3 recipe.py --design 설계.json --tune 새설계.json  고른 난이도와 라운드의 press 에 맞게 적의 체력을 옮긴다 (1분쯤)
    python3 recipe.py --design 설계.json 새맵.scx          다 보고 맵을 만든다 (1분쯤)

SPLASH_CLI(splash-cli 경로)와 SC_INSTALL(StarCraft 설치 폴더)이 있어야 한다. 못 노는 설계는 까닭과 고칠 칸을 모아 거절하고, 취향은 "알림:" 으로 말해 주기만 한다.
"""
import argparse
import json
import os
import re
import sys
import tempfile

from common import RecipeError, by_id, scmap, unit_table
import form
import plan as planning


def refuse(bad):
    rows = {}
    for b in dict.fromkeys(bad):
        rows.setdefault(re.split(r"[\[.: ]", b)[0], []).append(b)
    return "맵을 만들지 않습니다. 고칠 것:\n" + "\n".join(f"- {b}" for group in rows.values() for b in group)


def listing():
    out = ["이름 | 땅 사거리 | 하늘 사거리 | 피해(1 폭발 2 진동 3 일반) | 크기(1 작음 2 중간 3 큼) | 나는가"]
    for v in unit_table().values():
        if v["id"] >= 106 or "Turret" in v["name"] or "Critter" in v["name"]:
            continue
        w = by_id()[v["subunit1"]] if v["ground_weapon"] >= 130 and v["air_weapon"] >= 130 and v["subunit1"] != 228 else v
        out.append(f"{v['name']} | {w['ground_range'] / 32:.0f} | {w['air_range'] / 32:.0f} | {w['ground_dmg_type'] or w['air_dmg_type']} | {v['size']} | {'난다' if v['flyer'] else ''}".replace("| 0 |", "| - |"))
    return "\n".join(out)


def prepare(path, pieces=(), against=()):
    """설계를 읽고 땅 없이 볼 수 있는 것을 모두 본다. (Plan, 거절할 것, 알릴 것)"""
    import checks
    data = form.load(path, pieces)
    p = planning.Plan(data, os.path.dirname(os.path.abspath(path)) if isinstance(path, str) else ".")
    bad, look = checks.check(p)
    if not bad:
        bad += checks.copies(p, path if isinstance(path, str) else None, against)
    if not bad:
        try:                                       # 글의 자리표와 자리, 변수 칸이 모두 맞는지 한 번 짜 본다
            p.locations()
            import bake
            bake.units(p)
            from triggers import triggers
            triggers(p)
            p.slots = {k: {} for k in p.slots}
        except (RecipeError, KeyError) as e:
            bad.append(str(e) if isinstance(e, RecipeError) else f"설계에 {e} 가 없습니다")
    return p, bad, look


def build(path, out, pieces=(), against=(), say=print, quick=False, keep=False, extra=()):
    """설계 하나를 맵으로. quick 이면 난이도를 재지 않는다(같은 설계를 이미 잰 시험에서만)."""
    import bake
    import land
    import sim
    import world
    p, bad, look = prepare(path, pieces, against)
    if bad:
        raise RecipeError(refuse(bad))
    tmp = f"{out}.{os.getpid()}{os.path.splitext(out)[1]}"
    try:
        cli, ground = land.draw(p, tmp, look=keep)
        bad, look = bad + ground.faults, look + ground.notes
        report = []
        if not bad and not quick:
            b, n, report = sim.judge(sim.Field(p, ground))
            bad, look = bad + b, look + n
        for x in p.filled and [f"안 적어서 기본값이 들어간 칸: {', '.join(p.filled)}"] + look or look:
            say("알림:", x)
        for x in report:
            say(x)
        if bad:
            if keep:
                left = "-NOT-PLAYABLE".join(os.path.splitext(out))
                os.replace(tmp, left)
                say(f"땅만 그린 {left} 를 남겼습니다. 눈으로 볼 때만 씁니다")
            raise RecipeError(refuse(bad))
        made = bake.bake(p, cli, ground, extra)
        bad = shop_faults(tmp) + world.verify(p, world.load(p, cli, bake.layout(p, ground)))
        if bad:
            raise RecipeError("만든 맵이 이상합니다. 내보내지 않습니다.\n" + "\n".join(f"- {b}" for b in bad))
        say(f"저장한 맵을 다시 읽어 견줬습니다. 트리거 {len(made)}개, 로케이션 {len(p.locations())}개. 저장된 트리거를 돌려 이기고 지는 것도 봤습니다")
        os.replace(tmp, out)
        cli.path = out
        return p, cli, ground
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def shop_faults(path):
    """값이 안 보이는 상점과, 벽에 닿아 안 나오는 유닛."""
    import check_map
    from compare_maps import load
    saved, bad = load(path), []
    for where, pays in check_map.hidden_prices(saved)[0]:
        bad.append(f"로케이션 {where}: 미네랄 {', '.join(map(str, pays))} 이 드는데 가까이에서 값이 안 보입니다")
    for name, *at in check_map.no_room(path, saved):
        bad.append(f"{name} {tuple(at)}: 몸이 벽에 닿아 시작할 때 안 나옵니다. 그 자리를 벽에서 떼세요")
    return bad


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", nargs="?", help="만들 맵(.scx)")
    ap.add_argument("--design", help="설계 파일(JSON)")
    ap.add_argument("--piece", action="append", default=[], help="설계에 덧붙일 조각(JSON). 목록은 잇고 표는 덮는다")
    ap.add_argument("--against", action="append", default=[], help="앞서 만든 설계. 이것과 닮아도 거절한다")
    ap.add_argument("--triggers", help="맨 뒤에 붙일 트리거 글")
    ap.add_argument("--land", metavar="땅.scx", help="땅만 그려 잰다")
    ap.add_argument("--check", action="store_true", help="맵 없이 땅과 난이도까지 본다")
    ap.add_argument("--tune", metavar="새설계.json", help="적의 체력을 맞춘 설계를 적는다")
    ap.add_argument("--keep", action="store_true", help="거절돼도 땅만 그린 맵을 남긴다")
    ap.add_argument("--form", action="store_true", help="칸과 글을 보여 준다")
    ap.add_argument("--units", action="store_true", help="유닛을 보여 준다")
    a = ap.parse_args(argv)
    if a.form or a.units:
        print("\n".join(form.table()) if a.form else listing())
        return 0
    if not a.design:
        print(__doc__)
        print("설계 파일이 없습니다. NOTES.md 의 '조각 고르기' 를 보고 먼저 이것을 정하세요:")
        print("\n".join(f"- {name}: {what}" for spot, name, _s, must, what in form.FIELDS if not spot and must == "*"))
        return 2
    try:
        if a.land or a.check or a.tune:
            import land
            import sim
            p, bad, look = prepare(a.design, a.piece, a.against)
            with tempfile.TemporaryDirectory() as tmp:
                cli, ground = (None, None) if bad else land.draw(p, a.land or os.path.join(tmp, "m.scx"), look=True)
                if ground:
                    bad, look = bad + ground.faults, look + ground.notes
                    print(f"유닛이 설 칸 {[len(v) for v in ground.seats.values()]}, 사거리마다 덮는 길 {({k: f'{v:.0%}' for k, v in ground.cover.items()})}, 길이 {p.minutes():.1f}분")
                if not bad and a.tune:
                    field = sim.Field(p, ground)
                    sim.tune(field)
                    data = form.load(a.design, a.piece)
                    for k, f in p.foes.items():
                        data["foes"][k]["hp"] = f["hp"]
                    for m, row in zip(p.d["modes"], data.get("modes", [])):
                        row["hp"] = m["hp"]
                    if p.heads and not p.each and not p.fixed:
                        data.setdefault("options", {})["headcount"] = {"count": p.heads}
                    for b, row in zip(p.arena.get("bosses", []), (data.get("arena") or {}).get("bosses", [])):
                        row["hp"] = b["hp"]
                    for m, row in zip(p.mothers, data.get("mothers", [])):
                        if m["hp"]:
                            row["hp"] = m["hp"]
                    with open(a.tune, "w", encoding="utf-8") as f:
                        json.dump(data, f, ensure_ascii=False, indent=1)
                    print(f"{a.tune} 에 적었습니다")
                if not bad and not a.land:
                    b, n, text = sim.judge(sim.Field(p, ground))
                    bad, look = bad + b, look + n
                    print("\n".join(text))
            for x in look:
                print("알림:", x)
            if bad:
                raise RecipeError(refuse(bad))
            return 0
        if not a.out:
            raise RecipeError("만들 맵의 이름을 적으세요")
        extra = []
        if a.triggers:
            with open(a.triggers, encoding="utf-8") as f:
                extra = [t.strip() for t in re.split(r"^//-+//\s*$", f.read(), flags=re.M) if t.strip()]
        build(a.design, a.out, a.piece, a.against, keep=a.keep, extra=extra)
        print(a.out)
        return 0
    except (RecipeError, scmap.CliError) as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
