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

import _build
import _design
import _terrain
import balance


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    _design.add_options(ap)
    _build.add_extra_options(ap)
    a = ap.parse_args()
    d = _design.load(a)
    if not a.out or not a.out.lower().endswith(".scx"):
        ap.error("만들 맵 이름을 .scx 로 주세요 (브루드워 유닛을 씁니다)")
    make(d, a.out, _build.load_extra(d, a.extra_triggers, a.extra_objects), print)


def make(d, out, extra=((), None), say=lambda s: None):
    tmp = out + ".part.scx"
    try:
        cli = _build.build(d, tmp, extra)
        spots, bad, note = _terrain.measure(d, cli)
        say(f"지형: 바닥 {note['groups']}가지, 두대드 {note['doodads']:.1%}, 곧은 벽 {note['straight']:.0%}, "
            f"길 {note['lane']:.0f}칸, 설 자리 {min(note['stands'])}칸")
        refuse("지형", bad + _terrain.placed(cli))
        say(f"모의 (한 판 약 {_design.minutes(d):.0f}분):")
        bad, note = balance.judge(d, spots, say)
        refuse("난이도", bad)
        if not cli.roundtrip():
            raise _design.CliError("다시 열어 저장한 CHK 가 달라졌습니다")
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    say(f"{out}: 트리거 {len(_build.triggers(d)) + len(extra[0])}개 (얹은 것 {len(extra[0])}개)")
    return note


def refuse(part, bad):
    if bad:
        raise _design.CliError(f"{part} 검사에서 걸려 맵을 만들지 않았습니다.\n" + "\n".join(f"- {b}" for b in bad))


if __name__ == "__main__":
    try:
        main()
    except _design.CliError as e:
        sys.exit(f"실패: {e}")
