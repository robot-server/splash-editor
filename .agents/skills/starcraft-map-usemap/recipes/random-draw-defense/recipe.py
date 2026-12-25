#!/usr/bin/env python3
"""랜덤 뽑기 디펜스 맵을 만든다. 1~4인, 64x64.

    export SPLASH_CLI=... SC_INSTALL=...
    python3 recipe.py out.scx
    python3 recipe.py out.scx --unit t1a="Zerg Hydralisk" --theme my-theme.json

바꿀 수 있는 값과 놀이 규칙은 NOTES.md 에 있다.
"""
import argparse
import os
import sys

import _build


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", help="만들 맵 (.scx)")
    _build.add_options(ap)
    _build.add_extra_options(ap)
    a = ap.parse_args()
    if not a.out.lower().endswith(".scx"):
        ap.error("브루드워 유닛을 쓰므로 .scx 로 만듭니다")
    cfg = _build.load(a)
    extra = _build.load_extra(cfg, a.extra_triggers, a.extra_objects)
    tmp = a.out + ".part.scx"
    try:
        cli = _build.build(cfg, tmp, extra)
        if not cli.roundtrip():
            raise _build.CliError("다시 열어 저장한 CHK 가 달라졌습니다")
        os.replace(tmp, a.out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    print(f"{a.out}: 트리거 {len(_build.triggers(cfg)) + len(extra[0])}개 (얹은 것 {len(extra[0])}개)")


if __name__ == "__main__":
    try:
        main()
    except _build.CliError as e:
        sys.exit(f"실패: {e}")
