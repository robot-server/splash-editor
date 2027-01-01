#!/usr/bin/env python3
"""배운 맵 없이 도는 검사. 나눠 돌릴 수 있다: python3 test_recipe.py [refuse] [play] [asks] [map]   (SPLASH_CLI, SC_INSTALL 필요)

refuse  일부러 망친 설계가 거절되는가        play  트리거를 돌려 승패, 나간 사람, 뽑기, 규칙마다 맞게 도는가
asks    사용자가 할 법한 말이 설계만으로 되는가  map   맵을 만들어 다시 읽고 공통 검사를 통과하는가
"""
import collections
import copy
import os
import random
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import bank  # noqa: E402
import engine  # noqa: E402
import form  # noqa: E402
import recipe  # noqa: E402
import rules  # noqa: E402

STATS = recipe.unit_stats()
EX = {n: recipe.load(os.path.join(HERE, "examples", n + ".json")) for n in ("desert-teams", "ice-sums")}
DONE = collections.Counter()


def new(name="ice-sums"):
    return copy.deepcopy(EX[name])


def ok(cond, what):
    DONE["통과" if cond else "실패"] += 1
    if not cond:
        print("실패:", what)


def faults(d) -> list[str]:
    groups, _, _ = recipe.judge(d, STATS)
    return [x for k, v in groups.items() if k != "닮음" for x in v]


# --- 설계를 바꾸는 손 ---

def more(d, pool, n, board=None, answer=None, level=1):
    """뽑을 것을 넉넉히 채우는 시험용 문제."""
    board = board or next(iter(d["boards"]))
    ids = bank.lands(d, board)
    for i in range(n):
        q = dict(id=f"{pool}-t{i}", pool=pool, board=board, level=level, ask=f"시험 {pool} {i}번", answer=answer or ids[i % len(ids)], why="시험용 풀이", source="시험용으로 만든 근거 글")
        if any("picks" in x for x in d["questions"]):
            q["picks"] = {k: f"{k} {i}" for k in ids}
        d["questions"].append(q)
    return d


def score(d=None):
    """점수 겨루기로 바꾼다."""
    d = d or new()
    d["rules"] = dict(win=dict(by="score", alone=6), points=dict(right=2, wrong=1), same=0, gather="each", fall="stay")
    d["hud"] = dict(ore="right", gas="left", board="points")
    d["course"] = [s for s in d["course"] if "break" not in s]
    return d


def clear(d=None):
    d = d or new()
    d["rules"] = dict(win=dict(by="clear", need="half", goal=5, misses=2), same=0, gather="each", fall="stay")
    d["hud"], d["course"] = dict(ore="right", gas="left", board="points"), [s for s in d["course"] if "break" not in s]
    d["text"].update({"pass": "넘김", "fail": "놓침"})
    return d


def teams():
    """맞힌 사람마다 점수를 얻는 팀전. 1, 2번과 3, 4번이 맞선다."""
    d = new("desert-teams")
    d["rules"].update(team_count="each", teams=[dict(name="북", people=[1, 2, 5]), dict(name="남", people=[3, 4, 6, 7])])
    return d


def private(d):
    """저마다 따로 쓰는 무대."""
    d["map"]["size"] = [64, 128]
    b = d["boards"]["얼음판"]
    b["at"] = [[17, 4 + 15 * i] for i in range(d["players"])]
    return d


# --- 거절 ---

def refuse():
    def broken(want, change, name="ice-sums"):
        d = new(name)
        out = change(d)
        d = out if isinstance(out, dict) and "questions" in out else d
        got = faults(d)
        ok(any(want in x for x in got), f"'{want}' 로 거절해야 하는데 {got[:3]}")

    for n in EX:
        ok(not faults(new(n)), f"예시 {n}: {faults(new(n))[:3]}")
    q0 = lambda d: d["questions"][0]
    broken("근거가 없습니다", lambda d: q0(d).update(source="상식"))
    broken("빠졌습니다", lambda d: q0(d).pop("source"))
    broken("근거가 없습니다", lambda d: q0(d).update(source="  짧음 "))
    broken("아직 확인하지 않은", lambda d: q0(d).update(source="확인 안 함. 백과사전에서 볼 것"))
    broken("아직 확인하지 않은", lambda d: q0(d).update(source="백과사전에 있을 듯, 나중에 찾아볼 것"))
    broken("시간이 지나면", lambda d: q0(d).update(ask="현재 이 숫자가 가장 크다."))
    broken("화면에", lambda d: q0(d).update(ask="\n".join("줄" for _ in range(12))))
    broken("한 줄이", lambda d: q0(d).update(ask="가" * 40))
    broken("이라는 땅이 없습니다", lambda d: q0(d).update(answer="가운데"))
    broken("똑같은 문제", lambda d: d["questions"].append({**q0(d), "id": "또"}))
    broken("답이 틀렸습니다", lambda d: q0(d).update(proof=dict(left=["Zerg Zergling", "hp"], op="=", right=35, then="맞다")))          # 답은 '아니다' 로 적혀 있다
    broken("답이 틀렸습니다", lambda d: d["questions"][1].update(proof=dict(left=dict(shown="Zerg Zergling"), op="=", right=4, then="맞다"), show=[dict(at=1, make={"unit": "Zerg Zergling", "n": 3, "in": "왼쪽 금"})]))
    broken("하나씩 모두 적으세요", lambda d: q0(d)["picks"].pop("왼쪽"), "desert-teams")
    broken("똑같은 보기", lambda d: q0(d)["picks"].update(왼쪽="열하나"), "desert-teams")
    broken("자리가 놉니다", lambda d: d.update(players=4))
    d = new()
    d["players"], d["asked"] = 4, {"players": "넷이서만 할 거라고 함"}
    ok(not faults(d), f"까닭을 적었는데 막습니다 {faults(d)[:2]}")
    broken("tuned_for", lambda d: d.update(tuned_for=9))
    d = new()
    d["rules"]["lives"], d["difficulty"] = 1, "어려움"
    ok(not faults(d), f"목숨 1 을 막습니다 {faults(d)[:2]}")
    broken("상대가 없을 때", lambda d: (score(d), d["rules"]["win"].pop("alone"))[0])
    broken("이길 수 없습니다", lambda d: (clear(d), d["rules"]["win"].update(goal=20))[0])
    broken("아무 데나 서 있어도", lambda d: d["rules"].update(lives=9))
    broken("한 사람이 이길 확률", lambda d: d.update(difficulty="아주 어려움"))
    broken("번 뽑는데 문제는", lambda d: d["course"].extend([dict(draw="셈")] * 6))
    broken("vote 보다 앞에", lambda d: d["course"].append(dict(draw="vote")))
    broken("5번 이상", lambda d: d.update(course=d["course"][-3:]))
    broken("마지막은 문제로", lambda d: d["course"].append({"break": True, "board": "얼음판", "text": "쉼", "seconds": 5}))
    broken("사이가", lambda d: d["boards"]["얼음판"]["lands"][1].update(box=[12.5, 3, 10, 8]))
    broken("땅 안이거나", lambda d: d["boards"]["얼음판"].update(start=[5, 6]))
    broken("알아볼 것이 없습니다", lambda d: d["boards"]["얼음판"]["lands"][0].pop("mark"))
    broken("맵 밖", lambda d: d["boards"]["얼음판"].update(at=[[40, 24]]))
    broken("사람 수(7)만큼", lambda d: d["boards"]["얼음판"].update(at=[[2, 2], [2, 30]]))
    broken("혼자 돌아다니거나", lambda d: d.update(runner="Ursadon (Ice World Critter)", names={"Ursadon (Ice World Critter)": "곰"}))
    broken("설치본에 없습니다", lambda d: d["sounds"].update(win="sound\\Misc\\Nothing.wav"))
    broken("모르는 자리표", lambda d: d["text"].update(right="{name} 님 맞힘"))
    broken("모르는 칸", lambda d: d.update(boss=1))
    broken("안 만들어 줍니다", lambda d: d["look"].update(burst="Mineral Cluster Type 1"))
    broken("break 에서만", lambda d: q0(d).update(show=[dict(at=1, boom={"in": "왼쪽 금"})]))
    broken("좁아", lambda d: q0(d).update(show=[dict(at=1, make={"unit": "Protoss Carrier", "n": 50, "in": "왼쪽 금"})]))
    broken("늘 거는 것이 이득", lambda d: d["rules"].update(bet=dict(right=2)), "desert-teams")
    broken("teams", lambda d: d["rules"]["teams"][0].update(people=[1]), "desert-teams")
    broken("보이는 데가 없습니다", lambda d: d["hud"].update(ore="none", board="gas"))
    # 닮음
    twin = new()
    ok(any("같은 문제" in x for x in bank.likeness(twin, EX["ice-sums"], "예시")), "똑같은 설계를 안 막습니다")
    for q in twin["questions"]:
        q["ask"] = "전혀 다른 글 " + q["id"] * 3
    ok(any("문제만 바꾼" in x for x in bank.likeness(twin, EX["ice-sums"], "예시")), "문제만 바꾼 설계를 안 막습니다")
    twin["asked"] = {"similar": "사용자가 같은 틀로 해 달라고 함"}
    ok(not bank.likeness(twin, EX["ice-sums"], "예시"), "asked.similar 로 안 풀립니다")
    ok(not bank.likeness(EX["desert-teams"], EX["ice-sums"], "예시"), "두 예시가 닮았습니다")


    # 구역이 한눈에 갈려야 한다
    broken("brush(ISOM)", lambda d: d["map"]["paint"][1].update(how="brush"))


# --- 트리거 돌리기 ---

RIGHT, WRONG = (lambda who, c, s: True), (lambda who, c, s: False)
ends = lambda w: {k[-1]: v for k, v in w.ended.items()}
hears = lambda w, text, who=None: [t for t, p, x in w.said if text in x and (who is None or p == f"Player {who}")]


def play():
    go = lambda d, **k: engine.run(d, STATS, **k)[0]
    # 값마다 칸이 다르고, 저장할 때 바뀌는 이름을 안 쓴다
    for n in EX:
        cell = rules.cells(new(n), STATS)
        for who in (rules.OWN, [k for k in cell if k not in rules.OWN]):
            ok(len({STATS[cell[k]]["id"] for k in who}) == len(who) and "Unused Zerg Building 2" not in cell.values(), f"{n}: 두 값이 한 칸을 씁니다")
    # 어느 자리에 혼자 앉아도 이기고 진다. 죽은 자리에 적는 일이 없다
    for name in EX:
        for p in range(1, EX[name]["players"] + 1):
            a, b = go(new(name), present=(p,), seed=p), go(new(name), present=(p,), good=WRONG, seed=p)
            ok(ends(a) == {str(p): "Victory"} and ends(b) == {str(p): "Defeat"}, f"{name} {p}번 혼자: {ends(a)} {ends(b)}")
            ok(not a.ignored and not b.ignored, f"{name} {p}번: 게임이 무시하는 자리에 적습니다 {(a.ignored + b.ignored)[:2]}")
    # 목숨은 몇 명이 하든 같다
    for who in ((1,), (1, 2, 3)):
        w = go(new(), present=who, limit=400)
        ok(all(w.stock[f"Player {p}", "ore"] == EX["ice-sums"]["rules"]["lives"] for p in who), f"목숨이 사람 수로 달라집니다 {w.stock}")
    # 함께 이기는 사람은 한 바퀴에 끝난다
    d = new()
    d["rules"]["win"]["last_one"] = False
    marks = []
    w, _ = engine.run(d, STATS, present=(1, 2, 3), each=lambda w: marks.append(len(w.ended)))
    ok(set(ends(w).values()) == {"Victory"} and set(marks) == {0}, f"함께 이기기 {ends(w)} {set(marks)}")
    # 마지막 한 명
    w = go(new(), present=(1, 2, 3), good=lambda who, c, s: who == "Player 2")
    ok(ends(w) == {"1": "Defeat", "2": "Victory", "3": "Defeat"} and w.trail[-1][2] < 7, f"마지막 한 명 {ends(w)} {w.trail[-1]}")
    # 모두 틀림: 지기와 없던 일
    w = go(new(), present=(1, 2), good=WRONG)
    ok(set(ends(w).values()) == {"Defeat"}, f"모두 짐 {ends(w)}")
    d = new()
    d["rules"]["win"].update(wipe="undo", last_one=False)
    d["text"]["undo"] = "없던 일"
    w = go(d, present=(1, 2), good=WRONG)
    ok(hears(w, "없던 일") and set(ends(w).values()) == {"Victory"}, f"없던 일 {ends(w)}")
    w = go(d, present=(3,), good=WRONG)
    ok(ends(w) == {"3": "Defeat"}, "혼자인데 없던 일이 됩니다")
    # 도중에 나간 사람
    for stays in (True, False):
        w = go(new(), present=(1, 2, 3), each=lambda w: w.t == 700 and w.leave("Player 1", stays))
        ok(ends(w)["2"] == "Victory" == ends(w)["3"] and not [u for u in w.units if u[0] == rules.NOBODY], f"나간 사람 {ends(w)}")
    # 피하기: 가만히 있으면 왼쪽은 안 맞고, 왼쪽 금에 있으면 맞는다
    d = new()

    def stand(w):
        if w.var("phase") == rules.ASK and w.var("kind") == rules.BREAK:
            for u in w.find("Player 1", d["runner"]):
                u[2:] = [*w.middle("얼음판1 왼쪽 금"), None]
    w = go(d, each=stand)
    ok(hears(w, "얼음에 빠졌") and w.stock["Player 1", "ore"] == 1, f"boom {w.stock}")
    # 안 고르면 틀린 것, 연습은 안 잃는다
    w = go(new(), good=lambda who, c, s: None if s < 3 else True)
    ok(len(hears(w, "틀렸지만")) == 1 and len(hears(w, "목숨 -1")) == 1 and ends(w) == {"1": "Victory"}, "연습과 안 고름")
    # 뽑기: 한 판에 같은 문제가 안 나오고, 판마다 다르다
    seen = []
    for s in range(8):
        w = go(new(), seed=s)
        ids = [q for _, p, _s, q in w.trail if p == rules.ASK]
        ok(len(set(ids)) == len(ids) == 8, f"같은 문제가 또 나옵니다 {ids}")
        seen.append(tuple(ids))
    ok(len(set(seen)) >= 7, "판마다 같은 문제가 나옵니다")
    # 하나도 안 남을 때까지 뽑아도 안 멈춘다
    d = more(score(), "꽉", 7)
    d["course"] = [dict(draw="꽉")] * 7
    ok(all(len(ends(go(d, seed=s))) == 1 for s in range(4)), "묶음을 다 쓰면 멈춥니다")
    # 같은 답이 이어지는 것을 막는다
    d = more(score(), "섞", 14)
    d["course"], d["rules"]["same"] = [dict(draw="섞")] * 9, 2
    worst = 0
    for s in range(12):
        w, R = engine.run(d, STATS, seed=s)
        ans = [R.cards[q - 1]["answer"] for _, p, _s, q in w.trail if p == rules.ASK]
        run = max(len(m[0]) for m in re.finditer(r"(.)\1*", "".join("O" if a == "맞다" else "X" for a in ans)))
        worst = max(worst, run)
    ok(worst <= 2, f"rules.same 2 인데 {worst}번 이어집니다")
    # 점수: 1등, 동점, 연장, 먼저 닿기, 혼자의 목표
    w = go(score(), present=(1, 2), good=lambda who, c, s: who == "Player 1" or s % 2 == 0)
    ok(ends(w) == {"1": "Victory", "2": "Defeat"}, f"점수 {ends(w)} {w.score}")
    w = go(score(), present=(1, 2))
    ok(set(ends(w).values()) == {"Victory"}, "동점이면 함께 이깁니다")
    d = more(score(), "셈", 8)
    d["rules"]["win"]["overtime"], d["text"]["overtime"] = dict(draw=["셈"], max=2), "연장"
    w = go(d, present=(1, 2), good=lambda who, c, s: s <= 7 or who == "Player 1")
    ok(len(hears(w, "연장", 1)) == 1 and ends(w) == {"1": "Victory", "2": "Defeat"}, f"연장 {ends(w)}")
    w = go(d, present=(1, 2))
    ok(len(hears(w, "연장", 1)) == 2 and set(ends(w).values()) == {"Victory"}, "연장이 안 끝납니다")
    d = score()
    d["rules"]["win"]["reach"] = 4
    w = go(d, present=(1, 2), good=lambda who, c, s: who == "Player 2")
    ok(ends(w) == {"1": "Defeat", "2": "Victory"} and w.score["Player 2"] == 4, f"먼저 닿기 {w.score}")
    miss = random.Random(3)
    w = go(score(), good=lambda who, c, s: s <= 2)
    ok(ends(w) == {"1": "Defeat"}, "혼자의 목표에 모자란데 이깁니다")
    ok(go(score(), good=WRONG).score["Player 1"] == 0, "점수가 0 아래로 내려갑니다")
    del miss
    # 컴퓨터 상대
    d = score()
    d["rules"]["win"].pop("alone")
    d["rules"]["rival"] = dict(unit="Terran Ghost", when="alone", odds={"1": 1, "2": 1, "3": 1, "4": 1}, early=4)
    d["names"]["Terran Ghost"] = "상대"
    w = go(d, good=lambda who, c, s: s > 1)
    ok(ends(w) == {"1": "Defeat"} and w.score["Player 8"] >= 10, f"늘 맞히는 컴퓨터 {ends(w)} {w.score}")
    w = go(d, present=(1, 2))
    ok(not w.score["Player 8"] and not w.find("Player 8", "Terran Ghost"), "사람 상대가 있는데 컴퓨터가 끼어듭니다")
    d["rules"]["rival"]["odds"] = {}
    ok(ends(go(d)) == {"1": "Victory"}, "늘 틀리는 컴퓨터를 못 이깁니다")
    # 덤
    d = more(score(), "셈", 8)
    d["rules"].update(early=dict(left=3, points=5), streak=dict(every=3, points=10))
    d["text"].update(early="일찍", streak="연속")
    w = go(d)
    n = sum(1 for _, p, _s, _q in w.trail if p == rules.ASK)
    ok(len(hears(w, "연속")) == n // 3 and w.score["Player 1"] == len(hears(w, "맞습니다")) * 2 + len(hears(w, "일찍")) * 5 + n // 3 * 10 and hears(w, "일찍"), f"덤 {w.score}")
    # 다 함께
    w = go(clear(), present=(1, 2, 3), good=lambda who, c, s: who != "Player 3")
    ok(set(ends(w).values()) == {"Victory"} and w.var("clears") == 5, f"절반이면 넘김 {ends(w)}")
    d = clear()
    d["rules"]["win"]["need"] = "all"
    w = go(d, present=(1, 2, 3), good=lambda who, c, s: who != "Player 3")
    ok(set(ends(w).values()) == {"Defeat"} and w.var("misses") == 3, f"모두 맞혀야 넘김 {ends(w)}")
    # 팀
    w = go(teams(), present=(1, 2, 3), good=lambda who, c, s: who != "Player 3")
    ok(ends(w) == {"1": "Victory", "2": "Victory", "3": "Defeat"} and w.score["Player 1"] == w.score["Player 2"], f"팀 {ends(w)} {w.score}")
    w = go(teams(), present=(1, 2))
    ok(set(ends(w).values()) == {"Victory"}, "상대 팀이 없을 때 목표로 못 이깁니다")
    d = teams()
    d["rules"]["team_count"] = "all"
    w = go(d, present=(1, 2, 3), good=lambda who, c, s: who != "Player 2")
    ok(ends(w)["3"] == "Victory" and w.score["Player 1"] == 0, f"팀 모두 {w.score}")
    a, _ = engine.run(teams(), STATS, bet=True)
    b, _ = engine.run(teams(), STATS, good=WRONG, bet=True)
    ok(a.score["Player 1"] == 2 * 7 + 2 + 2 * 7 and b.score["Player 1"] == 0 and hears(b, "걸었다가"), f"걸기 {a.score} {b.score}")
    # 패자부활
    d = new()
    d["rules"]["win"]["last_one"] = False
    d["course"].insert(6, dict(draw="셈", revive=1, title="부활전"))
    d["text"]["back"] = "돌아옴"
    more(d, "셈", 4)
    d["stands"] = [2, 2, 6, 4]
    w = go(d, present=(1, 2), good=lambda who, c, s: who == "Player 1" or s > 3)
    ok(hears(w, "돌아옴", 2) and ends(w)["2"] == "Victory", f"부활 {ends(w)}")
    ok(not hears(go(d), "부활전"), "아무도 안 떨어졌는데 부활전을 합니다")
    # 저마다 따로 쓰는 무대
    w = go(private(new()), present=(2, 3))
    ok(set(ends(w).values()) == {"Victory"}, f"따로 쓰는 무대 {ends(w)}")
    # 투표
    d = more(more(score(), "가", 6), "나", 6)
    d["course"] = [dict(draw="셈"), dict(vote={"맞다": "가", "아니다": "나"}, board="얼음판", text="고르세요", seconds=6)] + [dict(draw="vote")] * 5
    d["text"]["voted"] = "주제 {pick}"
    picked = set()
    for s, g in ((1, RIGHT), (2, WRONG)):
        w, R = engine.run(d, STATS, seed=s, good=lambda who, c, slot: g(0, 0, 0) if c["kind"] == rules.VOTE else True)
        got = {R.cards[q - 1]["pool"] for _, p, slot, q in w.trail if p == rules.ASK and slot > 2}
        ok(len(got) == 1 and len(ends(w)) == 1, f"투표 {got}")
        picked |= got
    ok(picked == {"가", "나"}, f"투표한 대로 안 나옵니다 {picked}")
    # 보여 주기와 찍기
    d = score()
    for q in d["questions"][:6]:
        q["show"] = [dict(at=.5, make={"unit": "Zerg Zergling", "n": 3, "in": "왼쪽 금"}), dict(at=1.5, kill={"unit": "Zerg Zergling", "in": "왼쪽 금", "n": 1}), dict(at=2, sound="sound\\Misc\\Buzz.wav")]
    most = [0]
    w = go(d, each=lambda w: most.__setitem__(0, max(most[0], len(w.find("Player 8", "Zerg Zergling")))))
    ok(most[0] == 3 and w.heard and not w.find("Player 8", "Zerg Zergling"), f"보여 주기 {most}")
    lucky = collections.Counter()
    for s in range(30):
        w, R = engine.run(new(), STATS, seed=s, good=lambda who, c, slot: True)
        lucky[tuple(x for _, _p, x in w.said if "운이었" in x)] += 1
    ok(len(lucky) == 2 and min(lucky.values()) > 5, f"찍기 답이 쏠립니다 {list(lucky.values())}")
    # 화면에 나오는 글이 코드에 박혀 있지 않다
    d = new("desert-teams")
    raw = rules.Rules(d, rules.Say(d), STATS, {"천막": 20}).build()
    known = " ".join([*d["text"].values(), *[q["ask"] + q["why"] + "".join(q.get("picks", {}).values()) for q in d["questions"]], *[s.get("title", "") for s in d["course"]], str(d["boards"])])
    words = {w for x in re.findall(r'Display Text Message\([^,]+, "((?:\\.|[^"\\])*)"', raw) for w in re.findall(r"[가-힣]+", x)}
    ok(not {w for w in words if w not in known}, f"코드에 박힌 글 {[w for w in words if w not in known][:5]}")


# --- 사용자가 할 법한 말 ---

def asks():
    def eleven(d):                           # 여러 문제로 길게
        more(d, "셈", 40)
        d["course"] = [dict(draw="셈")] * 24
        d["rules"]["lives"], d["difficulty"] = 3, "보통"
        return d

    def space(d):
        d["map"].update(tileset=1, base="Space", paint=[{**p, "terrain": {"Ice": "Plating", "Snow": "Dark Platform", "Dirt": "Rusty Pit"}[p["terrain"]]} for p in d["map"]["paint"]])
        for x in d["boards"]["얼음판"]["lands"]:
            x["mark"]["terrain"] = "Plating"
        return d

    def rival(d):
        score(d)["rules"]["win"].pop("alone")
        d["rules"]["rival"] = dict(unit="Terran Ghost", when="always", odds={"1": 1, "2": .8, "3": .7, "4": .5}, early=4)
        d["rules"]["points"]["wrong"] = 2
        d["names"]["Terran Ghost"], d["difficulty"] = "컴퓨터", "보통"
        return d

    def vote(d):
        more(more(score(d), "음악", 8), "영화", 8)
        d["course"] = [dict(vote={"맞다": "음악", "아니다": "영화"}, board="얼음판", text="주제를 고르세요", seconds=8)] + [dict(draw="vote")] * 5
        d["text"]["voted"], d["difficulty"] = "{pick}", "쉬움"
        return d

    def triple(d):
        score(d)["course"][-1].update(worth=3)
        d["difficulty"], d["rules"]["win"]["alone"] = "보통", 12
        return d

    def hear(d):
        for q in d["questions"][:4]:
            q["show"] = [dict(at=.5, sound="sound\\Zerg\\Drone\\ZDrRdy00.wav")]
        return d

    def dodge(d):
        d["course"].insert(6, dict(d["course"][3], text="또 깨집니다"))
        return d

    def hard(d):
        for q in d["questions"]:
            q["level"] = max(q["level"], 4)
        d["pace"]["think"]["4"], d["difficulty"], d["rules"]["lives"], d["rules"]["win"]["last_one"] = 3, "아주 어려움", 2, False
        more(d, "셈", 6, level=4)
        d["course"] += [dict(draw="셈")] * 4
        return d

    def sudden(d):
        d["rules"]["lives"], d["difficulty"] = 1, "어려움"
        return d

    def eased(d):
        d["rules"]["lives"], d["difficulty"] = [2, 1], "보통"
        return d

    def together(d):
        clear(d)["rules"]["win"].update(need="all", goal=6, misses=1)
        d["tuned_for"] = 2
        d["difficulty"] = "아주 어려움"
        return d
    said = {"20문제 넘게 길게 해 줘": eleven, "우주 기지로 해 줘": space, "컴퓨터랑 겨루게 해 줘": rival, "주제는 우리가 투표로 고르게": vote, "마지막 문제는 점수 세 배로": triple,
            "소리 듣고 맞히는 문제도 넣어 줘": hear, "문제 사이에 폭탄 피하기를 더 넣어 줘": dodge, "아주 어렵게, 생각할 시간도 짧게": hard, "한 번 틀리면 바로 탈락": sudden, "혼자 할 때는 목숨을 더 줘": eased,
            "남이 어디로 갔는지 안 보이게": private, "모두 맞혀야 넘어가게": together, "두 팀으로 나눠서": lambda d: new("desert-teams")}
    for words, change in said.items():
        d = change(new())
        bad = faults(d)
        ok(not bad, f"{words}: {bad[:3]}")
        if not bad:
            w, _ = engine.run(d, STATS, present=(1, 2), seed=4)
            ok(len(ends(w)) == 2 and "Victory" in ends(w).values(), f"{words}: 끝이 안 납니다 {ends(w)}")
        if change in (space, private) and not bad:
            with tempfile.TemporaryDirectory() as tmp:
                _, bad, _, _ = recipe.paint(os.path.join(tmp, "g.scx"), d)
            ok(not bad, f"{words} 지형: {bad[:3]}")


# --- 맵 ---

def map_():
    with tempfile.TemporaryDirectory() as tmp:
        # 새는 칸과 끊긴 땅
        d = private(new())
        d["map"]["paint"].append(dict(how="tile", terrain="Snow", shape=[["b", 30, 2, 4, 50]]))
        ok(any("끊겨 있어야" in x for x in recipe.paint(os.path.join(tmp, "a.scx"), d)[1]), "따로 쓰는 무대가 이어졌는데 통과합니다")
        d = new()
        d["map"]["props"] = [dict(unit="Terran SCV", at=[3, 3]), dict(unit="Terran Bunker", at=[3, 8]), dict(unit="Terran Wraith", at=[3, 12])]
        got = [x for x in recipe.paint(os.path.join(tmp, "p.scx"), d)[1] if "몸이 벽에" in x]
        ok(len(got) == 1 and "SCV" in got[0], f"벽에 닿은 유닛 {got}")
        d = new()
        d["map"]["paint"].append(dict(how="tile", terrain="없음", board="얼음판", shape=[["b", 15, 2, 12, 1], ["b", 15, 11, 12, 1], ["b", 15, 2, 1, 10]]))
        ok(any("걸어서 갈 수 있는 곳이" in x for x in recipe.paint(os.path.join(tmp, "b.scx"), d)[1]), "끊긴 땅이 통과합니다")
        d = new()
        d["map"]["paint"][1]["terrain"] = "Ice"          # 왼쪽 땅이 길과 같은 색
        ok(any("어디까지가 그 땅인지" in x for x in recipe.paint(os.path.join(tmp, "e.scx"), d)[1]), "구역이 안 보이는데 통과합니다")
        d = new()
        for x in d["map"]["paint"][2:3] + [d["boards"]["얼음판"]["lands"][1], dict(shape=[d["map"]["paint"][0]["shape"][0]])]:
            box = x["box"] if "box" in x else x["shape"][0]
            if "box" in x:
                box[0] += 4
            elif box[1] == 13:
                box[3] += 4
            else:
                box[1] += 4
        ok(any("마음" in x or "왔다 갔다" in x for x in recipe.paint(os.path.join(tmp, "g.scx"), d)[1]), "땅 사이가 먼데 통과합니다")
        d = new("desert-teams")
        ok(recipe.locations(d)["천막1 왼쪽"][2:] == (11, 9), "테두리가 답으로 안 들어갑니다")
        d["boards"]["천막"]["lands"][0].pop("edge")
        ok(any("테두리가 1칸" in x for x in recipe.paint(os.path.join(tmp, "f.scx"), d)[1]), "답으로 안 치는 테두리가 통과합니다")
        cli = recipe.scmap.new_map(os.path.join(tmp, "n.scx"), 64, 64, 0, terrain="Dirt", melee=False)
        text = rules.trig(["Player 8"], ['Deaths("Player 8", "Unused Zerg Building 2", Exactly, 1)'], ['Set Deaths("Player 8", "Terran Academy", Set To, 1)']) + "\n"
        cli.apply_triggers(text)
        ok(bool(recipe.compiled(cli.path, text, STATS)), "다른 유닛으로 저장된 칸을 못 잡습니다. CLI 가 고쳐졌으면 이 줄과 rules.cells 의 예외를 지운다")
        out = os.path.join(tmp, "c.scx")
        recipe.build(out, new(), STATS)
        ok(recipe.scmap.Cli(out).info()["width"] == 64, "맵을 다시 못 엽니다")
        run = subprocess.run([sys.executable, os.path.join(HERE, "..", "..", "scripts", "check_map.py"), out], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        ok(run.returncode == 0, run.stdout + run.stderr)


if __name__ == "__main__":
    todo = {"refuse": refuse, "play": play, "asks": asks, "map": map_}
    for name in sys.argv[1:] or todo:
        todo[name]()
    print(" ".join(sys.argv[1:] or todo), dict(DONE))
    sys.exit(bool(DONE["실패"]))
