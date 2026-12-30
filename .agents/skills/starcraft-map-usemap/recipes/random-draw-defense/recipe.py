#!/usr/bin/env python3
"""랜덤 뽑기 디펜스의 뼈대. 설계 파일을 받아 맵을 만든다.

    export SPLASH_CLI=... SC_INSTALL=...
    python3 recipe.py --design 설계.json out.scx

정해진 맵은 없다. 무엇을 어떤 차례로 정하는지는 NOTES.md 의 "새 맵을 설계하는 순서" 에 있다.
설계가 기준에 못 미치면 까닭과 고칠 방향을 알려 주고 맵을 내보내지 않는다.
"""
import argparse
import os
import sys
import tempfile

import _build
import _design
import _terrain
import balance

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts"))
import fix_names     # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    _design.add_options(ap)
    _build.add_extra_options(ap)
    ap.add_argument("--keep-rejected", action="store_true",
                    help="거절돼도 지형을 볼 수 있게 맵을 남긴다. 이름 끝에 '-쓰면안됨' 이 붙는다")
    ap.add_argument("--seeds", metavar="처음-끝", help="맵을 만들지 않고, 지형만 seed 마다 그려 걸리는 것을 보여 준다 (예: 1-12)")
    a = ap.parse_args()
    keep = a.out and os.path.splitext(a.out)[0] + "-쓰면안됨.scx" if a.keep_rejected else None
    try:
        d = _design.load(a)
    except _design.Rejected as e:
        if keep:
            try:
                _terrain.paint(e.design, keep)
                print(f"지형만 그려 두었습니다 (쓰면 안 되는 맵): {keep}")
            except Exception as why:  # noqa: BLE001  좌표가 틀리면 그리다 죽는다. 거절한 까닭을 가리지 않는다
                print(f"지형도 못 그렸습니다: {why}")
        raise
    if a.seeds:
        return try_seeds(d, a.seeds)
    if not a.out or not a.out.lower().endswith(".scx"):
        ap.error("만들 맵 이름을 .scx 로 주세요 (브루드워 유닛을 씁니다)")
    make(d, a.out, _build.load_extra(d, a.extra_triggers, a.extra_objects), print, keep)


def try_seeds(d, span):
    """seed 마다 지형만 그려 잰다. 절벽 그림이 달라져 설 자리가 조금씩 달라진다. 하나에 3초쯤 걸린다."""
    first, _, last = span.partition("-")
    if not first.isdigit() or not (last or first).isdigit():
        raise _design.CliError("--seeds 는 1-12 처럼 적습니다")
    for seed in range(int(first), int(last or first) + 1):
        d.map["seed"] = seed
        with tempfile.TemporaryDirectory() as folder:
            cli = _terrain.paint(d, os.path.join(folder, "seed.scx"))
            bad = _terrain.measure(d, cli)[1]
        print(f"seed {seed}: " + ("지형 통과" if not bad else f"{len(bad)}가지. " + " / ".join(b.split(". ")[0] for b in bad[:3])), flush=True)


def make(d, out, extra=((), None), say=lambda s: None, keep=None):
    tmp = out + ".part.scx"
    try:
        cli = _build.build(d, tmp, extra)
        saved = _build.differs(d, cli, extra[0])
        spots, ground, note = _terrain.measure(d, cli)
        ground += _terrain.placed(cli)
        say(f"지형: 바닥 {note['groups']}가지, 두대드 {note['doodads']:.1%}, 곧은 벽 {note['straight']:.0%}, "
            f"길 {note['lane']:.0f}칸, 설 자리 {min(note['stands'])}칸")
        hard = []
        if min(note["stands"]) >= _terrain.MIN_STANDS:
            say(f"모의 (한 판 약 {_design.minutes(d):.0f}분):")
            hard, note = balance.judge(d, spots, say)
            if hard and ground:
                hard.append("지형을 고치면 이 숫자도 달라집니다. 지형부터 고치세요")
        if saved or ground or hard:
            if keep:
                os.replace(tmp, keep)
                say(f"쓰면 안 되는 맵으로 남겼습니다: {keep}")
            raise _design.Rejected(_design.report("검사에서 걸려 맵을 내보내지 않았습니다.", [
                ("저장된 값", "같은 유닛을 두 번 적은 곳", saved), ("지형", "map.terrain 의 파일, zone, common", ground),
                ("난이도", "rounds, bosses, rules, merges, roles.defenders 의 power" + (", options" if d.options else ""), hard)]))
        fix_names.apply(cli.path)     # 지은 이름이 게임에 나오게 한다. 능력치와 무기 피해는 그대로다
        if not cli.roundtrip():
            raise _design.CliError("다시 열어 저장한 CHK 가 달라졌습니다")
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    say(f"{out}: 트리거 {len(_build.triggers(d)) + len(extra[0])}개 (얹은 것 {len(extra[0])}개), 저장된 값이 설계와 같음")
    return note


if __name__ == "__main__":
    try:
        main()
    except _design.CliError as e:
        sys.exit(f"실패: {e}")
