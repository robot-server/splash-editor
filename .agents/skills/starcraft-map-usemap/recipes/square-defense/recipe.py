#!/usr/bin/env python3
"""개인 사각 디펜스를 설계 파일대로 만든다. 남의 맵은 열지 않는다.

    python3 recipe.py --design 내설계.json 새맵.scx
    python3 recipe.py --design 내설계.json 새맵.scx --unit rifle="Terran Firebat" --set rules.stack_limit=120
    python3 recipe.py --design 내설계.json 새맵.scx --options 선택항목.json
    python3 recipe.py --design 내설계.json 새맵.scx --extra-triggers 더.txt --extra-map 더.json
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import _build  # noqa: E402
import alike  # noqa: E402
from design import FORMAT, CliError, add_options, load, refuse  # noqa: E402

ASK = """설계가 없어 만들지 않습니다. 이 레시피에는 정해진 맵이 없습니다. 먼저 아래를 정해 설계 파일로 적으세요.

  1. 컨셉 한 문장과 플레이어가 계속 하는 고민 두세 가지
  2. 몇 명이 하는지, 맵 크기와 타일셋, 구역의 모양과 적이 도는 길
  3. 난이도(easy, normal, hard, brutal)와 끝맺음(clear, survive, boss, last_one)
  4. 파는 유닛, 강화(계열 수, 시작 단계, 값이 오르는지), 교환권을 쓸지와 몇 가지일지
  5. 라운드 수와 시간, 라운드마다 무엇이 어느 입구에서 언제 몰려 나오는지, 보스
  6. 쌓임 한도, 돈이 들어오는 속도
  7. 제목, 이름, 안내문

정하는 차례와 고를 수 있는 폭은 NOTES.md 의 "새 맵을 설계하는 순서" 에, 적는 칸은 `recipe.py --format` 에 있습니다.
examples/ 는 적는 법을 보는 곳입니다. 베껴서 조금 고치지 말고 새로 설계하세요."""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    add_options(ap)
    ap.add_argument("--extra-triggers", action="append", default=[], metavar="글.txt", help="레시피 트리거 뒤에 붙일 트리거")
    ap.add_argument("--extra-map", action="append", default=[], metavar="더.json", help="더 놓을 로케이션과 유닛")
    ap.add_argument("--against", action="append", default=[], metavar="설계.json", help="앞서 만든 설계. 이것과 너무 비슷해도 거절한다")
    ap.add_argument("--keep-rejected", action="store_true", help="거절돼도 땅을 볼 수 있게 '-불합격' 을 붙인 맵을 남긴다")
    ap.add_argument("--format", action="store_true", help="설계 파일에 적는 칸을 모두 보여 준다")
    args = ap.parse_args()
    if args.format:
        print("\n".join(" | ".join(row) for row in FORMAT))
        return
    if not args.design:
        sys.exit(ASK)
    if not args.out or not args.out.lower().endswith(".scx"):
        ap.error("만들 맵의 이름(.scx)이 필요합니다")
    try:
        des = load(args.design, args.unit, args.set, args.options)
        if same := list(alike.copied(des, args.design, args.against)):
            raise CliError(refuse(same))
        _build.build(des, args.out, args.extra_triggers, args.extra_map, keep=args.keep_rejected)
    except (CliError, KeyError, OSError, ValueError) as e:
        sys.exit(f"설계에 {e} 이(가) 없습니다" if isinstance(e, KeyError) else str(e))
    for s in dict.fromkeys(des.notes):
        print("알림:", s)
    print(f"만들었습니다: {args.out}  (라운드트립 일치)")


if __name__ == "__main__":
    main()
