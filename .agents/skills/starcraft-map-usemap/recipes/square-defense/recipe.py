#!/usr/bin/env python3
"""말굽 언덕 디펜스를 처음부터 만든다. 남의 맵은 열지 않는다.

    python3 recipe.py 새맵.scx
    python3 recipe.py 새맵.scx --theme 내테마.json --unit cannon="Protoss Dragoon"
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import _build  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", help="만들 맵 (.scx)")
    _build.add_options(ap)
    args = ap.parse_args()
    try:
        cli = _build.build(_build.load(args), args.out)
    except _build.CliError as e:
        sys.exit(f"실패: {e}")
    print(f"만들었습니다: {args.out}  라운드트립 {'일치' if cli.roundtrip() else '불일치'}")


if __name__ == "__main__":
    main()
