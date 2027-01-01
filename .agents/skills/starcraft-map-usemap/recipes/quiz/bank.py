"""문제와 규칙이 말이 되는지, 시간이 넉넉한지, 이길 확률이 고른 난이도에 맞는지 본다. 문제는 여기에 하나도 없다."""
from __future__ import annotations

import collections
import math
import random
import re

import form
from form import has

TPS = 23.81 / 2                              # 1초에 트리거가 도는 바퀴
SEATS = 7                                    # 사람이 앉을 수 있는 가장 많은 자리. 컴퓨터는 P8 하나만 쓴다
LINES, WIDE, SNUG = 11, 62, 54               # 화면에 남는 줄, 한 줄의 폭(한글 한 자가 2). 남의 유즈맵 41장의 줄 4653개 가운데 95%가 62 안이다
KNOW = {1: .9, 2: .65, 3: .4, 4: .2}         # 어려움마다 답을 아는 사람의 비율. 짐작한 값이다. 모르면 찍는다
BANDS = {"쉬움": (.7, 1.0), "보통": (.4, .85), "어려움": (.15, .55), "아주 어려움": (.02, .25)}
SPEED = {"Terran Marine": 4, "Jim Raynor (Marine)": 4, "Terran Ghost": 4, "Sarah Kerrigan (Ghost)": 4, "Samir Duran (Ghost)": 4, "Alexei Stukov (Ghost)": 4, "Terran Firebat": 4,
         "Gui Montag (Firebat)": 4, "Terran Medic": 4, "Terran Goliath": 4.57, "Alan Schezar (Goliath)": 4.57, "Terran Civilian": 4, "Terran Siege Tank (Tank Mode)": 4,
         "Edmund Duke (Tank Mode)": 4, "Zerg Zergling": 5.49, "Devouring One (Zergling)": 5.49, "Zerg Hydralisk": 3.66, "Hunter Killer (Hydralisk)": 3.66, "Zerg Ultralisk": 5.12,
         "Torrasque (Ultralisk)": 5.12, "Zerg Broodling": 6, "Infested Kerrigan (Infested Terran)": 4, "Protoss Zealot": 4, "Fenix (Zealot)": 4, "Protoss Dragoon": 5,
         "Fenix (Dragoon)": 5, "Protoss Dark Templar": 4.92, "Zeratul (Dark Templar)": 4.92, "Protoss Archon": 5}      # 설치본 표에 속도가 없는 유닛의 픽셀/프레임
CRITTERS = ("Rhynadon (Badlands Critter)", "Bengalaas (Jungle Critter)", "Scantid (Desert Critter)", "Kakaru (Twilight Critter)", "Ragnasaur (Ashworld Critter)", "Ursadon (Ice World Critter)")
NOW = re.compile(r"현재|지금|최신|최근|요즘|올해|작년|이번 시즌|현역|세계 기록|신기록|역대 최|통산|현직|랭킹|가장 많이 팔린|인구가 가장|가장 높은 건물")
TOUCHY = re.compile(r"대통령|국회의원|정당|선거|종교|교회|이슬람|기독교|불교|장애인|자살|성별|동성애|인종|못생|멍청|바보|뚱뚱|비하|욕설")
LAZY = re.compile(r"^(상식|일반 상식|그냥|당연|기억|내 기억|누구나 안다|인터넷|위키|검색)[\s.다임]*$")
RAW = re.compile(r"확인 ?안|미확인|확인 ?(못|전|필요|예정)|찾아볼|아는 대로|기억으로|아마|추정")          # 틀린 답이 하나라도 있으면 퀴즈로 못 쓴다
SHOWS = ("make", "order", "move", "remove", "kill")


def ticks(sec: float) -> int:
    return max(1, round(sec * TPS))


def seen(text: str) -> int:
    """읽을 글자 수. 색과 빈칸, 줄바꿈은 안 센다."""
    return sum(c > " " for c in text)


def wide(line: str) -> int:
    return sum(2 if ord(c) > 255 else 1 for c in line if c >= " ")


def pace(name, stats):
    return SPEED.get(name, stats[name]["speed"] / 256)


def lands(d, board):
    return [x["id"] for x in d["boards"][board]["lands"]]


def zone(land) -> list:
    """그 땅을 고른 것으로 치는 네모. 둘레에 두른 테두리까지다."""
    (x, y, w, h), e = land["box"], land.get("edge", 0)
    l, t, r, b = e if isinstance(e, list) else [e] * 4
    return [x - l, y - t, w + l + r, h + t + b]


def pools(d):
    out = collections.defaultdict(list)
    fixed = {s["ask"] for s in d["course"] if "ask" in s}
    for q in d["questions"]:
        if q["id"] not in fixed:
            out[q["pool"]].append(q)
    return out


def drawn(d, step) -> list[tuple]:
    """이 차례에 뽑을 수 있는 묶음 이름들. 투표로 정한 것이면 여러 벌이다."""
    want = step["draw"]
    if want == "vote":
        return sorted({(p,) for s in d["course"] if "vote" in s for p in s["vote"].values()})
    return [tuple(sorted(want if isinstance(want, list) else [want]))]


def asks(d):
    return [s for s in d["course"] if "draw" in s or "ask" in s]


# --- 시간 ---

def walk_seconds(d, stats, reach, board) -> float:
    return reach.get(board, 8) * 32 / (pace(d["runner"], stats) * 23.81)


def limit(d, stats, reach, q, say) -> float:
    """푸는 시간(초). 글을 읽거나 보여 주는 것을 다 본 다음 생각하고 걸어간다."""
    if "seconds" in q:
        return q["seconds"]
    last = max([a["at"] for a in q.get("show", [])], default=0)
    return max(seen(say.question(q)) / d["pace"]["read"], last) + d["pace"]["think"][str(q["level"])] + walk_seconds(d, stats, reach, q["board"]) + 1


def least(d, stats, reach, q, say) -> float:
    last = max([a["at"] for a in q.get("show", [])], default=0)
    return max(seen(say.question(q)) / 10, last) + walk_seconds(d, stats, reach, q["board"]) + .5


def hold(d, q, say) -> float:
    return max(3, 1.5 + seen(say.reveal(q)) / d["pace"]["read"]) + d["pace"]["after"]


def minutes(d, stats, reach, say) -> float:
    total, bank, by = d["start"]["seconds"], pools(d), {q["id"]: q for q in d["questions"]}
    for s in d["course"]:
        total += d["pace"]["ready"]
        pick = [by[s["ask"]]] if "ask" in s else [q for p in drawn(d, s)[0] for q in bank[p]] if "draw" in s else []
        total += sum(limit(d, stats, reach, q, say) + hold(d, q, say) for q in pick) / len(pick) if pick else s["seconds"] + 3
    return (total + 8) / 60


# --- 문제 ---

def value(x, q, stats):
    if isinstance(x, list):
        if x[0] not in stats or x[1] not in stats[x[0]]:
            raise ValueError(f"{x[0]} 의 {x[1]} 을 설치본에서 못 찾았습니다")
        return stats[x[0]][x[1]]
    if isinstance(x, dict):
        how, unit = next(iter(x.items()))
        left = 0
        for a in sorted(q.get("show", []), key=lambda a: a["at"]):
            if a.get("make", {}).get("unit") == unit:
                left += a["make"]["n"]
            if how == "remain" and a.get("kill", {}).get("unit") == unit:
                if "n" not in a["kill"]:
                    raise ValueError("show 의 kill 에 몇 마리인지(n) 적어야 남은 수를 셉니다")
                left -= a["kill"]["n"]
        return left
    return x


def grams(text: str) -> set:
    t = re.sub(r"[^0-9A-Za-z가-힣]", "", text)
    return {t[i:i + 2] for i in range(len(t) - 1)}


def alike(a: str, b: str) -> float:
    x, y = grams(a), grams(b)
    return 2 * len(x & y) / max(1, len(x) + len(y))


def questions(d, stats, say) -> tuple[list[str], list[str]]:
    bad, look, seen_id, texts = [], [], set(), []
    for q in d["questions"]:
        w = f"questions[{q['id']}]"
        if q["id"] in seen_id:
            bad.append(f"{w}: id 가 겹칩니다")
        seen_id.add(q["id"])
        if q["board"] not in d["boards"]:
            bad.append(f"{w}.board: {q['board']} 이라는 무대가 없습니다")
            continue
        ids = lands(d, q["board"])
        if q["answer"] not in [*ids, "?"]:
            bad.append(f"{w}.answer: {q['answer']} 이라는 땅이 없습니다. {', '.join(ids)} 가운데 적으세요")
        if q["level"] not in KNOW:
            bad.append(f"{w}.level: 1~4 로 적으세요")
        elif str(q["level"]) not in d["pace"]["think"]:
            bad.append(f"pace.think: 어려움 {q['level']} 의 생각할 시간이 빠졌습니다")
        if "picks" in q:
            if set(q["picks"]) != set(ids):
                bad.append(f"{w}.picks: 무대의 땅 {', '.join(ids)} 에 하나씩 모두 적으세요. 빈 땅이 있으면 답이 아니라는 것이 보입니다")
            if len({re.sub(r"\s", "", x) for x in q["picks"].values()}) < len(q["picks"]):
                bad.append(f"{w}.picks: 똑같은 보기가 있습니다. 답이 둘이 됩니다")
        if any(x.startswith(w) for x in bad):          # 땅이나 보기가 안 맞으면 글을 채울 수 없다
            continue
        # 근거
        src = q["source"].strip()
        if q["answer"] != "?" and (seen(src) < 8 or LAZY.match(src) or src == q["why"].strip()):
            bad.append(f"{w}.source: 근거가 없습니다. 무엇에서 어떻게 확인했는지 적으세요. 못 적겠으면 그 문제를 빼세요")
        if RAW.search(src):
            bad.append(f"{w}.source: 아직 확인하지 않은 문제입니다. 믿을 만한 자료를 찾아 답을 확인하고 어떤 자료인지 적으세요. 못 찾거나 자료끼리 엇갈리면 그 문제를 빼세요")
        when = NOW.search(re.sub(r"'[^']*'|\"[^\"]*\"", "", q["ask"]))          # 따옴표 안은 낱말을 묻는 것이다
        if when and not (q.get("as_of") and q["as_of"] in q["ask"]):
            bad.append(f"{w}.ask: '{when[0]}' 은 시간이 지나면 답이 바뀝니다. 안 바뀌는 문제로 고치거나, ask 에 때를 적고(예: 어느 해 기준) as_of 에 똑같이 적으세요")
        touch = TOUCHY.search(q["ask"] + " ".join(q.get("picks", {}).values()) + q["why"])
        if touch:
            look.append(f"{w}: '{touch[0]}' 이 나옵니다. 실존 인물을 놀리거나 사람을 가르는 내용이면 빼세요")
        if "proof" in q:
            p = q["proof"]
            try:
                a, b = value(p["left"], q, stats), value(p["right"], q, stats)
            except ValueError as e:
                bad.append(f"{w}.proof: {e}")
            else:
                true = {"=": a == b, "<": a < b, ">": a > b}[p["op"]]
                if p["then"] not in ids:
                    bad.append(f"{w}.proof.then: {p['then']} 이라는 땅이 없습니다")
                elif true != (q["answer"] == p["then"]):
                    bad.append(f"{w}.answer: 답이 틀렸습니다. 재 보니 {a} {p['op']} {b} 은 {'맞습니다' if true else '틀립니다'}")
                nums = [x for x in (p["left"], p["right"]) if form.num(x)]
                if p["op"] == "=" and "picks" in q and nums and str(nums[0]) not in re.findall(r"\d+(?:\.\d+)?", q["picks"].get(p["then"], "")):
                    bad.append(f"{w}.proof: {p['then']} 의 보기에 {nums[0]} 이 없습니다. 다른 보기를 확인했습니다")
        # 글
        for name, text in (("ask", say.question(q)), ("why", say.reveal(q))):
            bad += lines(text, f"{w}.{name}", LINES if name == "ask" else LINES - 1)
            look += [f"{w}.{name}: 한 줄이 깁니다({wide(x)}칸). {SNUG}칸(한글 {SNUG // 2}자) 안에서 줄을 바꾸면 읽기 쉽습니다" for x in text.split("\n") if SNUG < wide(x) <= WIDE][:1]
        if q["answer"] == "?" and "proof" in q:
            bad.append(f"{w}: 랜덤으로 정하는 문제에는 proof 를 적지 않습니다")
        body = q["ask"] + "".join(sorted(q.get("picks", {}).values())) + str(q.get("show", ""))
        for other, t in texts:
            if re.sub(r"\W", "", t) == re.sub(r"\W", "", body):
                bad.append(f"{w}: {other} 과 똑같은 문제입니다")
            elif "show" not in q and alike(t, body) > .85:
                look.append(f"{w}: {other} 과 거의 같은 문제입니다")
        texts.append((q["id"], body))
    if bad:
        return bad, look
    # 답이 쏠렸나
    for name in d["boards"]:
        sure = [q for q in d["questions"] if q["board"] == name and q["answer"] != "?"]
        if len(sure) < 6:
            continue
        n, count = len(lands(d, name)), collections.Counter(q["answer"] for q in sure)
        share = " ".join(f"{k} {count[k]}" for k in lands(d, name))
        if max(count.values()) / len(sure) > min(.95, 1 / n + .17):
            look.append(f"boards.{name}: 답이 쏠렸습니다({share}). 한 땅에만 서 있어도 자주 맞습니다")
        picky = [q for q in sure if "picks" in q]
        longest = sum(seen(q["picks"][q["answer"]]) > max(seen(v) for k, v in q["picks"].items() if k != q["answer"]) for q in picky)
        if len(picky) >= 6 and longest / len(picky) > 1 / n + .25:
            look.append(f"boards.{name}: 가장 긴 보기가 답인 문제가 {len(picky)}개 가운데 {longest}개입니다. 몰라도 긴 것을 고르면 맞습니다")
    return bad, look


def lines(text: str, where: str, most: int) -> list[str]:
    rows, bad = text.split("\n"), []
    if len(rows) > most:
        bad.append(f"{where}: 화면에 {len(rows)}줄입니다. {most}줄을 넘으면 앞줄이 밀려 사라집니다")
    bad += [f"{where}: 한 줄이 {wide(x)}칸입니다({x.strip()[:16]}…). 한글은 2칸으로 세어 {WIDE}칸 안에서 줄을 바꾸세요" for x in rows if wide(x) > WIDE]
    odd = {c for c in text if c < " " and c not in "\n\2\3\4\6\7\x12\x13"}
    if odd:
        bad.append(f"{where}: 쓰지 않는 색이 있습니다: {', '.join(f'0x{ord(c):02X}' for c in sorted(odd))}. 노랑 03, 흰색 04, 빨강 06, 초록 07, 기본 02, 가운데 맞춤 13 만 씁니다")
    return bad


# --- 규칙과 차례 ---

def rules(d, stats) -> tuple[list[str], list[str]]:
    bad, look, r, w = [], [], d["rules"], d["rules"]["win"]
    n, by = d["players"], w["by"]
    say = lambda ok, text: None if ok else bad.append(text)
    say(1 <= n <= SEATS, f"players: 1~{SEATS} 명입니다. 8번 자리는 컴퓨터가 씁니다")
    say(n >= SEATS or "players" in d.get("asked", {}), f"players: {n}명이라 {SEATS - n}자리가 놉니다. {SEATS}로 늘리거나 이 칸을 빼세요. 사용자가 적은 인원을 바랐으면 asked.players 에 그 말을 적으세요")
    say(1 <= d["tuned_for"] <= n, f"tuned_for: 1~{n} 명으로 적으세요")
    say(d["difficulty"] in BANDS, f"difficulty: {', '.join(BANDS)} 가운데 고르세요")
    if by not in ("alive", "score", "team", "clear"):
        return bad + ["rules.win.by: alive, score, team, clear 가운데 고르세요"], look
    allow = {"alive": {"last_one", "wipe"}, "score": {"reach", "alone", "overtime", "wipe"}, "team": {"reach", "alone", "overtime", "wipe"}, "clear": {"need", "goal", "misses"}}[by]
    bad += [f"rules.win.{k}: {by} 에는 안 씁니다. 빼세요" for k in w if k not in allow | {"by"}]
    say(0 <= r["same"] <= 9, "rules.same: 0~9 로 적으세요")
    say(r["gather"] in ("each", "stay"), "rules.gather: each 나 stay 로 적으세요")
    say(r["fall"] in ("kill", "stay"), "rules.fall: kill 이나 stay 로 적으세요")
    life = form.TYPES["both"][0](r.get("lives", 0)) and (r["lives"] if isinstance(r["lives"], list) else [r["lives"]] * 2)
    if by == "alive":
        say(life, "rules.lives: alive 는 목숨이 있어야 합니다. 정수나 [혼자, 모두] 로 적으세요")
        say("last_one" in w, "rules.win.last_one: 여럿이 하다 한 명만 남았을 때 바로 끝낼지(true) 끝까지 갈지(false) 정하세요")
    if life:
        if life[0] != life[1]:
            look.append(f"rules.lives: 사람 수에 따라 {life[0]}개에서 {life[1]}개로 달라집니다. 사용자가 보정을 바라지 않았으면 정수 하나로 적으세요")
        if by != "clear":
            say(w.get("wipe") in ("lose", "undo"), "rules.win.wipe: 남은 사람이 한 문제에 다 떨어지면 모두 질지(lose) 없던 일로 할지(undo) 정하세요")
        if by == "alive" and w.get("wipe") == "undo":
            look.append("rules.win.wipe: undo 는 여럿이 늘 같은 땅에 붙어 다니면 절대 안 집니다. 서로 겨루는 맵이 아니면 lose 가 낫습니다")
    elif "wipe" in w:
        bad.append("rules.win.wipe: 목숨이 없으면 떨어지는 사람도 없습니다. 빼세요")
    if by in ("score", "team"):
        say("points" in r, "rules.points: 맞히면 몇 점, 틀리면 몇 점 깎을지 정하세요")
        say("rival" in r or "alone" in w, "rules: 상대가 없을 때 무엇을 이겨야 하는지 없습니다. 컴퓨터와 겨루게 rival 을 두거나 win.alone 에 넘겨야 할 점수를 적으세요")
        if "rival" in r and r["rival"]["when"] not in ("alone", "always"):
            bad.append("rules.rival.when: alone 이나 always 로 적으세요")
    else:
        bad += [f"rules.{k}: score 나 team 에서만 씁니다. {by} 에서는 빼세요" for k in ("rival", "points", "early") if k in r]
    if by == "team":
        who = [p for t in r.get("teams", []) for p in t["people"]]
        say(2 <= len(r.get("teams", [])) <= 4 and sorted(who) == list(range(1, n + 1)), f"rules.teams: 2~4팀에 1~{n}번을 한 번씩 나눠 적으세요")
        say(r.get("team_count") in ("each", "any", "most", "all"), "rules.team_count: 팀 점수를 어떻게 셀지 each, any, most, all 가운데 정하세요")
        size = [len(t["people"]) for t in r.get("teams", [])]
        if size and r.get("team_count") == "each" and max(size) != min(size):
            look.append("rules.team_count: each 인데 팀의 사람 수가 다릅니다. 사람이 많은 팀이 유리합니다. any 나 most 를 생각해 보세요")
    else:
        bad += [f"rules.{k}: team 에서만 씁니다" for k in ("teams", "team_count") if k in r]
    if by == "clear":
        for k, why in (("need", "몇 명이 맞혀야 넘어가는지"), ("goal", "몇 문제를 넘겨야 이기는지"), ("misses", "몇 번까지 놓쳐도 되는지")):
            say(k in w, f"rules.win.{k}: {why} 정하세요")
    for k in ("streak", "bet"):
        if k in r:
            if not set(r[k]) & {"points", "lives", "right", "gain", "wrong"}:
                bad.append(f"rules.{k}: 무엇을 주거나 잃는지 없습니다")
            if by not in ("score", "team") and set(r[k]) & {"points", "right", "wrong"}:
                bad.append(f"rules.{k}: {by} 에는 점수가 없습니다. 목숨으로 적으세요")
            if not life and set(r[k]) & {"lives", "gain"}:
                bad.append(f"rules.{k}: 목숨이 없는 판입니다. 점수로 적으세요")
    if "bet" in r and not (r["bet"].get("right") or r["bet"].get("gain")):
        bad.append("rules.bet: 맞혔을 때 얻는 것(right 나 gain)이 없습니다. 아무도 안 겁니다")
    if "bet" in r and not (r["bet"].get("wrong") or r["bet"].get("lives")):
        bad.append("rules.bet: 틀렸을 때 잃는 것(wrong 이나 lives)이 없습니다. 늘 거는 것이 이득이라 고민이 없습니다")
    if "streak" in r and r["streak"]["every"] < 2:
        bad.append("rules.streak.every: 2 이상으로 하세요")
    for k in ("ore", "gas"):
        if d["hud"][k] not in ("lives", "right", "streak", "left", "none"):
            bad.append(f"hud.{k}: lives right streak left none 가운데 적으세요")
        if d["hud"][k] == "lives" and not life or d["hud"][k] == "streak" and "streak" not in r:
            bad.append(f"hud.{k}: 이 규칙에는 {d['hud'][k]} 이 없습니다")
    if d["hud"]["board"] not in ("points", "ore", "gas") or d["hud"]["board"] != "points" and d["hud"][d["hud"]["board"]] == "none":
        bad.append("hud.board: points 나, 무엇을 보일지 정해 둔 ore, gas 로 적으세요")
    if by in ("score", "team") and d["hud"]["board"] != "points":
        bad.append("hud.board: 점수로 겨루는 판이라 점수판에는 points 가 보여야 합니다")
    if life and "lives" not in (d["hud"]["ore"], d["hud"]["gas"]):
        bad.append("hud: 목숨이 있는데 보이는 데가 없습니다. ore 나 gas 를 lives 로 하세요")
    p = d["pace"]
    say(4 <= p["read"] <= 10, "pace.read: 1초에 4~10자로 하세요. 이보다 빠르면 다 못 읽습니다")
    say(1 <= p["ready"] <= 8 and p["after"] <= 8, "pace.ready 는 1~8초, pace.after 는 0~8초로 하세요")
    say(5 <= d["start"]["seconds"] <= 60, "start.seconds: 5~60초로 하세요")
    if d["start"]["seconds"] + p["ready"] > 12:
        look.append(f"start.seconds: 첫 문제가 {d['start']['seconds'] + p['ready']:.0f}초 뒤에 뜹니다. 10초 안에 안 뜨면 고장 난 줄 압니다. 줄이고, 긴 설명은 목표창에 적으세요")
    # 차례
    bank, by_id, topics = pools(d), {q["id"]: q for q in d["questions"]}, 0
    say(len(asks(d)) >= 5, f"course: 문제가 {len(asks(d))}번뿐입니다. 5번 이상 내세요")
    for i, s in enumerate(d["course"], 1):
        c, kind = f"course[{i}번째]", [k for k in ("draw", "ask", "vote", "break") if k in s]
        if len(kind) != 1:
            bad.append(f"{c}: draw, ask, vote, break 가운데 하나만 적으세요")
            continue
        kind = kind[0]
        if kind in ("vote", "break"):
            if not {"board", "text", "seconds"} <= set(s) or s["board"] not in d["boards"] or s["seconds"] < 4:
                bad.append(f"{c}: {kind} 에는 board(있는 무대), text, seconds(4초 이상) 를 적으세요")
                continue
            if set(s) & {"worth", "safe", "revive"}:
                bad.append(f"{c}: worth, safe, revive 는 문제에만 적습니다")
            bad += lines(s["text"], f"{c}.text", LINES)
        if kind == "vote":
            topics += 1
            if len(s["vote"]) < 2 or set(s["vote"]) - set(lands(d, s["board"])):
                bad.append(f"{c}.vote: 그 무대의 땅 가운데 둘 이상에 묶음을 하나씩 적으세요")
            bad += [f"{c}.vote: {p} 라는 묶음이 없습니다" for p in s["vote"].values() if p not in bank]
        if kind == "ask" and s["ask"] not in by_id:
            bad.append(f"{c}.ask: {s['ask']} 라는 문제가 없습니다")
        if kind == "draw":
            if s["draw"] == "vote" and not topics:
                bad.append(f"{c}.draw: vote 보다 앞에 투표하는 차례가 없습니다")
            bad += [f"{c}.draw: {p} 라는 묶음이 없습니다" for ps in (drawn(d, s) if s["draw"] != "vote" or topics else []) for p in ps if p not in bank]
        if "worth" in s and not (2 <= s["worth"] <= 5 and by in ("score", "team")):
            bad.append(f"{c}.worth: 점수로 겨루는 판에서 2~5배로 적으세요")
        if "revive" in s and not (life and 1 <= s["revive"] <= 9):
            bad.append(f"{c}.revive: 목숨이 있는 판에서 1~9 로 적으세요")
        if "revive" in s and "title" not in s:
            bad.append(f"{c}.title: 패자부활전은 건너뛸 수 있어 문제 번호에 안 듭니다. 알리는 글을 따로 적으세요")
        if "title" in s:
            bad += lines(s["title"], f"{c}.title", LINES)
        if s.get("show") and kind != "break":
            bad.append(f"{c}.show: 문제에 보여 줄 것은 questions 의 show 에 적으세요. 여기 것은 break 에만 씁니다")
    if d["course"] and not ("draw" in d["course"][-1] or "ask" in d["course"][-1]):
        bad.append("course: 마지막은 문제로 끝내세요")
    fixed = [s["ask"] for s in d["course"] if "ask" in s]
    if len(set(fixed)) < len(fixed):
        bad.append("course: 같은 문제를 ask 로 두 번 냅니다")
    if bad:
        return bad, look
    more = [{"draw": w["overtime"]["draw"]}] * w["overtime"]["max"] if "overtime" in w else []
    if more and not 1 <= w["overtime"]["max"] <= 5 or more and w["overtime"]["draw"] == "vote" or any(p not in bank for s in more[:1] for p in drawn(d, s)[0]):
        return bad + ["rules.win.overtime: draw 는 있는 묶음, max 는 1~5 로 적으세요"], look
    votes = [p for s in d["course"] if "vote" in s for p in s["vote"].values()] or [None]
    short = {}
    for topic in dict.fromkeys(votes):
        want = collections.Counter((topic,) if s["draw"] == "vote" else drawn(d, s)[0] for s in [*d["course"], *more] if "draw" in s)
        for group in want:
            need = sum(c for g, c in want.items() if set(g) <= set(group))
            have = sum(len(bank[p]) for p in group)
            short[group] = (need, have)
    for group, (need, have) in short.items():
        name = ", ".join(group)
        if have < need:
            bad.append(f"questions: 묶음 {name} 에서 {need}번 뽑는데 문제는 {have}개입니다. 문제를 더 쓰거나 차례를 줄이세요")
        elif have < need * 1.5 and "repeat" not in d.get("asked", {}):
            look.append(f"questions: 묶음 {name} 은 {need}번 뽑는데 {have}개뿐입니다. 다시 하면 거의 같은 문제가 나옵니다. {math.ceil(need * 1.5)}개 넘게 두면 할 때마다 달라집니다")
    used = {p for g in short for p in g}
    look += [f"questions: 묶음 {p} 은 아무 데서도 안 뽑습니다({len(qs)}개)" for p, qs in bank.items() if p not in used]
    scoring = [s for s in asks(d)]
    if by == "clear":
        goal, miss, total = w["goal"], w["misses"], len(scoring)
        if goal > total:
            bad.append(f"rules.win.goal: 문제가 {total}번인데 {goal}번 넘겨야 합니다. 이길 수 없습니다")
        elif goal + miss > total:
            look.append(f"rules.win.misses: {miss}번까지 놓쳐도 된다지만, {total}번 가운데 {goal}번을 넘겨야 하니 {total - goal}번만 놓쳐도 집니다. 글과 맞는지 보세요")
        if isinstance(w["need"], int) and w["need"] > 1:
            look.append(f"rules.win.need: {w['need']}명입니다. 사람이 그보다 적으면 모두 맞혀야 넘어갑니다")
    if by in ("score", "team"):
        top = most(d)
        if top > 300:
            bad.append(f"rules.points: 가장 높은 점수가 {top}입니다. 300 안으로 줄이세요. 점수를 견주는 트리거가 점수만큼 듭니다")
        if w.get("alone", 0) > top:
            bad.append(f"rules.win.alone: 다 맞혀도 {top}점인데 {w['alone']}점을 넘겨야 합니다")
        if w.get("reach", 0) > top:
            bad.append(f"rules.win.reach: 다 맞혀도 {top}점이라 {w['reach']}점에 못 닿습니다")
    return bad, look


def most(d) -> int:
    """한 사람(팀이면 한 팀)이 얻을 수 있는 가장 높은 점수. 넉넉하게 잡는다."""
    r = d["rules"]
    if "points" not in r:
        return len(asks(d))
    top_q = max([q.get("points", 0) for q in d["questions"]] + [r["points"]["right"]])
    each = max(len(t["people"]) for t in r["teams"]) if r["win"]["by"] == "team" else 1
    n = len(asks(d)) + r["win"].get("overtime", {}).get("max", 0)
    base = sum(top_q * s.get("worth", 1) for s in asks(d)) + r["win"].get("overtime", {}).get("max", 0) * top_q
    extra = n * (r.get("early", {}).get("points", 0) + r.get("bet", {}).get("right", 0)) + (n // r["streak"]["every"] * r["streak"].get("points", 0) if "streak" in r else 0)
    gifts = sum(a["gift"].get("points", 0) for s in d["course"] for a in s.get("show", []) if "gift" in a)
    return base * (each if r.get("team_count", "each") == "each" else 1) + (extra + gifts) * each


# --- 유닛과 자리 ---

def cast(d) -> dict[str, str]:
    """맵에 나오는 유닛 → 어디에 쓰나."""
    out = {d["runner"]: "runner"}
    for p in d["map"].get("props", []):
        out[p["unit"]] = "map.props"
    for k, b in d["boards"].items():
        for x in b["lands"]:
            if "sign" in x:
                out[x["sign"]["unit"]] = f"boards.{k}.lands[{x['id']}].sign"
    for x in d["questions"] + d["course"]:
        for a in x.get("show", []):
            for act in a.values():
                if isinstance(act, dict):
                    for u in (act.get("unit"), act.get("burst")):
                        if u:
                            out[u] = "show"
    if "burst" in d["look"]:
        out[d["look"]["burst"]] = "look.burst"
    if has(d, "rules", "rival"):
        out[d["rules"]["rival"]["unit"]] = "rules.rival"
    return out


def units(d, stats) -> list[str]:
    bad, run, use = [], d["runner"], cast(d)
    bad += [f"{why}: {u} 라는 유닛이 없습니다" for u, why in use.items() if u not in stats]
    if bad:
        return bad
    mover = lambda u: stats[u]["id"] < 106 and stats[u]["speed"] and u not in CRITTERS and not stats[u]["permanent_cloak"] and stats[u]["staredit_avail"] & 2 and u not in ("Zerg Larva", "Map Revealer", "Protoss Scarab", "Nuclear Missile", "Spider Mine") and "Siege Mode" not in u
    if not mover(run):
        bad.append(f"runner: {run} 은 사람이 못 움직이거나, 혼자 돌아다니거나, 안 보이거나, 트리거로 못 만듭니다")
    if has(d, "rules", "rival") and not mover(d["rules"]["rival"]["unit"]):
        bad.append("rules.rival.unit: 스스로 걷거나 나는 보통 유닛으로 하세요")
    for u, why in use.items():
        if why in ("show", "look.burst") and not stats[u]["staredit_avail"] & 2:
            bad.append(f"{why}: {u} 은 게임이 트리거로 안 만들어 줍니다")
        if why == "show" and stats[u]["permanent_cloak"]:
            bad.append(f"show: {u} 은 투명해서 안 보입니다")
        if why.startswith(("map.props", "boards")) and u == run:
            bad.append(f"{why}: runner 와 같은 유닛입니다. 나간 사람의 유닛을 치울 때 함께 사라집니다")
    fixed = [p["unit"] for p in d["map"].get("props", [])]
    if "rival" in d["rules"] and (d["rules"]["rival"]["unit"] == run or use[d["rules"]["rival"]["unit"]] != "rules.rival" or d["rules"]["rival"]["unit"] in fixed):
        bad.append("rules.rival.unit: 다른 데 쓰는 유닛입니다. 겹치지 않는 것으로 하세요")
    shown = {a[k]["unit"] for x in d["questions"] + d["course"] for a in x.get("show", []) for k in SHOWS if k in a}
    if has(d, "rules", "rival") and d["rules"]["rival"]["unit"] in shown | {d["look"].get("burst")}:
        bad.append("rules.rival.unit: 문제에서 보여 주는 유닛이라 함께 치워집니다")
    need = [run] + [x["sign"]["unit"] for b in d["boards"].values() for x in b["lands"] if "sign" in x] + ([d["rules"]["rival"]["unit"]] if has(d, "rules", "rival") else [])
    bad += [f"names.{u}: 빠졌습니다. {use[u]} 로 나옵니다" for u in dict.fromkeys(need) if u not in d["names"]]
    bad += [f"{k}.{u}: 맵에 안 나오는 유닛입니다" for k in ("names", "stats") for u in d.get(k, {}) if u not in use]
    signs = collections.Counter((x["sign"]["unit"], k) for k, b in d["boards"].items() for x in b["lands"] if "sign" in x)
    bad += [f"boards.{k}: 이름표 {u} 을 두 땅에 씁니다. 이름은 유닛 종류마다 하나라 구별이 안 됩니다" for (u, k), c in signs.items() if c > 1]
    return bad


def boards(d, stats) -> list[str]:
    import ground
    bad, (W, H), n, m = [], d["map"]["size"], d["players"], d["map"]
    if W not in ground.SIZES or H not in ground.SIZES or m["tileset"] not in range(8):
        return [f"map: 크기는 가로세로 {ground.SIZES}, 타일셋은 0~7 가운데 고르세요"]
    kinds, brush = [*ground.names(m["tileset"]), ground.VOID], m["tileset"] != 2
    if m["base"] not in kinds:
        bad.append(f"map.base: {m['base']} 은 이 타일셋에 없습니다. {', '.join(kinds)}")
    for i, p in enumerate(m["paint"]):
        w = f"map.paint[{i}]"
        if p["how"] not in ("brush", "tile", "wall") or p["how"] == "brush" and not brush:
            bad.append(f"{w}.how: brush, tile, wall 가운데 고르세요. 타일셋 2 는 brush 를 못 씁니다")
        if p["how"] == "brush" and "isom" not in d.get("asked", {}):
            bad.append(f"{w}.how: brush(ISOM)는 경계가 비스듬하고 번져서 어디까지가 어느 땅인지 흐려집니다. tile 로 반듯하게 칠하세요. 사용자가 자연스러운 지형을 바라면 asked.isom 에 그 말을 적으세요")
        if p["how"] == "wall" and m["tileset"] not in ground.WALLS:
            bad.append(f"{w}: 타일셋 {m['tileset']} 에는 건물 벽이 없습니다. 없음 이나 못 걷는 지형으로 막으세요")
        if p["how"] != "wall" and (p.get("terrain") not in kinds or p["how"] == "brush" and p.get("terrain") == ground.VOID):
            bad.append(f"{w}.terrain: {p.get('terrain')} 은 못 씁니다. {', '.join(kinds)}" + (" (없음 은 tile 로)" if p["how"] == "brush" else ""))
        if "board" in p and p["board"] not in d["boards"]:
            bad.append(f"{w}.board: 그런 무대가 없습니다")
        if p["how"] == "wall" and any(s[0] == "b" and (s[1] % 2 or s[3] % 2 or s[1] != int(s[1]) or s[2] != int(s[2])) for s in p["shape"]):
            bad.append(f"{w}: 벽 네모의 왼쪽 끝과 너비는 짝수, 위쪽은 정수여야 그림이 이어집니다")
    if d["start"]["board"] not in d["boards"]:
        bad.append("start.board: 그런 무대가 없습니다")
    for p in m.get("props", []):
        if "board" in p and p["board"] not in d["boards"]:
            bad.append(f"map.props: {p['board']} 이라는 무대가 없습니다")
    for name, b in d["boards"].items():
        w, ids = f"boards.{name}", [x["id"] for x in b["lands"]]
        if not 2 <= len(ids) <= 8 or len(set(ids)) < len(ids):
            bad.append(f"{w}.lands: 서로 다른 이름의 땅 2~8개로 하세요")
        if len(b["at"]) not in (1, n):
            bad.append(f"{w}.at: 다 같이 쓰면 1개, 저마다 따로 쓰면 사람 수({n})만큼 적으세요. 지금 {len(b['at'])}개입니다")
        if len(b["at"]) > 1 and "rival" in d["rules"]:
            bad.append(f"{w}.at: 저마다 따로 쓰는 무대에는 컴퓨터 상대가 설 데가 없습니다. 하나로 하거나 rival 을 빼세요")
        if set(b["places"]) & set(ids) or {"start", "view"} & {*b["places"], *ids}:
            bad.append(f"{w}.places: 땅과 같은 이름이나 start, view 는 못 씁니다")
        rects = [(x["id"], zone(x)) for x in b["lands"]]
        for i, (a, p) in enumerate(rects):
            for c, q in rects[:i]:
                gap = max(p[0] - q[0] - q[2], q[0] - p[0] - p[2], p[1] - q[1] - q[3], q[1] - p[1] - p[3])
                if gap < 1.5:
                    bad.append(f"{w}.lands: {c} 과 {a} 사이가 {max(0, gap):.1f}칸입니다. 1.5칸 넘게 띄우세요. 가운데 걸친 사람이 두 땅에 다 서 있게 됩니다")
            sx, sy = b["start"]
            if p[0] - 1 < sx < p[0] + p[2] + 1 and p[1] - 1 < sy < p[1] + p[3] + 1:
                bad.append(f"{w}.start: {a} 땅 안이거나 바로 옆입니다. 가만히 있어도 고른 것이 됩니다")
        for x in b["lands"]:
            y = f"{w}.lands[{x['id']}]"
            if not ("mark" in x or "sign" in x):
                bad.append(f"{y}: 어느 땅인지 알아볼 것이 없습니다. mark 나 sign 을 적으세요")
            if "mark" in x:
                k = x["mark"]
                if k["terrain"] not in kinds[:-1] or ("glyph" in k) == ("draw" in k) or "glyph" in k and k["glyph"] not in ground.FONT:
                    bad.append(f"{y}.mark: terrain 은 이 타일셋의 걷는 바닥, 그림은 glyph({' '.join(ground.FONT)}) 나 draw 가운데 하나로 적으세요")
                elif any(not ground.glyph(k, (ox + x["box"][0], oy + x["box"][1], *x["box"][2:]))[0] for ox, oy in b["at"]):
                    bad.append(f"{y}.mark: 땅이 작아 글자가 안 들어갑니다. 땅을 키우거나 sign 을 쓰세요")
            if ("inner" in x) != ("bet" in d["rules"]):
                bad.append(f"{y}.inner: rules.bet 을 쓰면 땅마다 거는 자리를 적고, 안 쓰면 빼세요")
            elif "inner" in x:
                a, i = x["box"], x["inner"]
                if not (a[0] <= i[0] and a[1] <= i[1] and i[0] + i[2] <= a[0] + a[2] and i[1] + i[3] <= a[1] + a[3]) or i[2] * i[3] > a[2] * a[3] * .5:
                    bad.append(f"{y}.inner: 땅 안에 들어가고 땅의 절반보다 작아야 합니다")
        for ox, oy in b["at"]:
            for key, (x, y, a, c) in [*[(i, r) for i, r in rects], *b["places"].items(), ("start", [b["start"][0] - 2, b["start"][1] - 2, 4, 4]), ("view", [*b.get("view", b["start"]), 0, 0])]:
                if ox + x < 0 or oy + y < 0 or ox + x + a > W or oy + y + c > H:
                    bad.append(f"{w}: {key} 이 맵 밖으로 나갑니다")
    if "stands" in d and (d["stands"][0] < 0 or d["stands"][1] < 0 or d["stands"][0] + d["stands"][2] > W or d["stands"][1] + d["stands"][3] > H):
        bad.append("stands: 맵 밖입니다")
    if "stands" in d and "lives" not in d["rules"]:
        bad.append("stands: 떨어지는 사람이 없는 판입니다. 빼세요")
    # 보여 주는 것
    for where, x in [(f"questions[{q['id']}]", q) for q in d["questions"]] + [(f"course[{i}번째]", s) for i, s in enumerate(d["course"], 1)]:
        spots = d["boards"].get(x.get("board"), {"places": {}, "lands": []})
        rooms, made = {**spots["places"], **{z["id"]: z["box"] for z in spots["lands"]}}, collections.Counter()
        for a in sorted(x.get("show", []), key=lambda a: a["at"]):
            k = next(k for k in a if k != "at")
            v = a[k]
            if "seconds" in x and a["at"] >= x["seconds"]:
                bad.append(f"{where}.show: {a['at']}초에 할 일이 {x['seconds']}초인 시간 밖입니다")
            if not isinstance(v, dict):
                if k == "say":
                    bad += lines(v, f"{where}.show.say", LINES)
                continue
            if k in ("boom", "gift") and "break" not in x:
                bad.append(f"{where}.show: {k} 은 break 에서만 씁니다")
            for p in ("in", "from", "to"):
                if p in v and v[p] not in rooms:
                    bad.append(f"{where}.show: {v[p]} 이라는 자리가 무대 {x.get('board')} 의 places 나 lands 에 없습니다")
            if k == "make" and v["in"] in rooms and v["unit"] in stats:
                r, z = stats[v["unit"]], rooms[v["in"]]
                body = max((r["body"][0] + r["body"][2] + 4) * (r["body"][1] + r["body"][3] + 4), r["place_w"] * r["place_h"] * 1024 if r["id"] > 105 else 0)
                if v["n"] * body > z[2] * z[3] * 1024 * .8:
                    bad.append(f"{where}.show: {v['in']} 이 좁아 {v['unit']} {v['n']}마리가 다 안 나옵니다. 자리를 키우거나 나눠 놓으세요")
                if not 1 <= v["n"] <= 60:
                    bad.append(f"{where}.show: 한 번에 1~60마리까지입니다")
                made[v["unit"]] += v["n"]
            if k in ("order", "move", "remove", "kill") and not made[v["unit"]]:
                bad.append(f"{where}.show: {v['unit']} 을 만들기 전에 {k} 를 합니다")
            if k == "order" and v["how"] not in ("move", "patrol", "attack"):
                bad.append(f"{where}.show.order.how: move, patrol, attack 가운데 고르세요")
            if k == "gift" and not (v.get("points") or v.get("lives")):
                bad.append(f"{where}.show.gift: points 나 lives 를 적으세요")
            if k == "gift" and (v.get("points") and "points" not in d["rules"] or v.get("lives") and "lives" not in d["rules"]):
                bad.append(f"{where}.show.gift: 이 규칙에 없는 것을 줍니다")
    return bad


# --- 이길 확률 ---

class Odds:
    """트리거를 돌리지 않고 규칙만 따라 여러 판을 해 본다. 어려움마다 아는 비율은 짐작이라 큰 그림만 본다."""

    def __init__(self, d, games=1500, seed=7):
        self.d, self.games, self.rng = d, games, random.Random(seed)
        self.bank, self.by = pools(d), {q["id"]: q for q in d["questions"]}

    def correct(self, q, how):
        n = len(lands(self.d, q["board"]))
        if how == "guess" or q["answer"] == "?":
            return self.rng.random() < 1 / n
        if isinstance(how, int):
            ids = lands(self.d, q["board"])
            return ids[how % n] == q["answer"]
        k = KNOW[q["level"]]
        return self.rng.random() < k + (1 - k) / n

    def play(self, people=1, how="know"):
        """(이긴 사람 수, 맞힌 수들, 점수들, 마지막 차례)."""
        d, r, w, rng = self.d, self.d["rules"], self.d["rules"]["win"], self.rng
        used, topic, span = set(), None, max(1, d["players"] - 1)
        low, high = (r["lives"] if isinstance(r.get("lives"), list) else [r.get("lives", 1)] * 2)
        life = [round(low + (high - low) * (people - 1) / span)] * people
        pts, run, got, clears, misses, rival = [0] * people, [0] * people, [0] * people, 0, 0, 0
        need = {"half": math.ceil(people / 2), "most": people // 2 + 1, "all": people}.get(w.get("need"), min(people, w.get("need", 1)) if isinstance(w.get("need", 1), int) else 1)
        for at, s in enumerate(d["course"], 1):
            if "vote" in s:
                topic = (rng.choice(sorted(set(s["vote"].values()))),)
            if "vote" in s or "break" in s:
                continue
            if s.get("revive") and all(x > 0 for x in life):
                continue
            if "ask" in s:
                q = self.by[s["ask"]]
            else:
                group = topic if s["draw"] == "vote" else drawn(d, s)[0]
                q = rng.choice([q for p in group for q in self.bank[p] if q["id"] not in used])
            used.add(q["id"])
            before, ok = life[:], [self.correct(q, how) for _ in range(people)]
            mult = s.get("worth", 1)
            here = [i for i in range(people) if life[i] > 0 or s.get("revive")]
            for i in here:
                if ok[i]:
                    got[i] += 1
                    run[i] += 1
                    pts[i] += q.get("points", r.get("points", {}).get("right", 1)) * mult + (r["early"]["points"] if "early" in r and rng.random() < .5 else 0)
                    if life[i] <= 0:
                        life[i] = s["revive"]
                    if "streak" in r and run[i] >= r["streak"]["every"]:
                        run[i], pts[i], life[i] = 0, pts[i] + r["streak"].get("points", 0), life[i] + r["streak"].get("lives", 0)
                else:
                    run[i] = 0
                    if life[i] > 0 and not s.get("safe"):
                        pts[i] = max(0, pts[i] - r.get("points", {}).get("wrong", 0) * mult)
                        if "lives" in r:
                            life[i] -= 1
            if people > 1 and w.get("wipe") == "undo" and all(x <= 0 for x in life):
                life = before
            if "rival" in r and rng.random() < r["rival"]["odds"].get(str(q["level"]), 0):
                rival += q.get("points", r["points"]["right"]) * mult
            good = sum(ok[i] for i in here)
            clears, misses = clears + (good >= min(need, len(here)) and good > 0), misses + (good < min(need, len(here)) or not good)
            alive = sum(x > 0 for x in life)
            if w["by"] == "clear" and (clears >= w["goal"] or misses > w["misses"]) or "lives" in r and (not alive or people > 1 and w.get("last_one") and alive == 1) or max(pts) >= w.get("reach", 1e9):
                break
        if w["by"] == "alive":
            won = sum(x > 0 for x in life)
        elif w["by"] == "clear":
            won = people if clears >= w["goal"] and any(x > 0 for x in life) else 0
        elif people == 1:
            won = int(pts[0] >= max(1, rival) if "rival" in r else pts[0] >= w["alone"])
        else:
            won = sum(p == max(pts) for p in pts)
        return won, got, pts, at

    def rate(self, people=1, how="know"):
        """(한 사람이 이길 확률, 맞힌 수, 간 데까지)."""
        rows = [self.play(people, how) for _ in range(self.games)]
        return sum(r[0] for r in rows) / len(rows) / people, sum(r[1][0] for r in rows) / len(rows), sum(r[3] for r in rows) / len(rows) / len(self.d["course"])


def streaks(d, games=600) -> tuple[float, float]:
    """같은 답이 다섯 번 넘게 이어지는 판의 비율과, 답을 고르게 섞었을 때의 비율."""
    out = []
    for fair in (False, True):
        o, long = Odds(d, seed=3), 0
        for _ in range(games):
            used, last, run, worst, topic = set(), None, 0, 0, None
            for s in d["course"]:
                if "vote" in s:
                    topic = (o.rng.choice(sorted(set(s["vote"].values()))),)
                if not ("draw" in s or "ask" in s):
                    continue
                left = [o.by[s["ask"]]] if "ask" in s else [q for p in (topic if s["draw"] == "vote" else drawn(d, s)[0]) for q in o.bank[p] if q["id"] not in used]
                other = [q for q in left if (q["board"], q["answer"]) != last] if d["rules"]["same"] and run >= d["rules"]["same"] else []
                q = o.rng.choice(other or left)
                used.add(q["id"])
                key = (q["board"], o.rng.choice(lands(d, q["board"])) if fair or q["answer"] == "?" else q["answer"])
                run = run + 1 if key == last else 1
                last, worst = key, max(worst, run)
            long += worst >= 5
        out.append(long / games)
    return tuple(out)


def difficulty(d) -> tuple[list[str], list[str], list[str]]:
    """(고칠 것, 볼 것, 알릴 것)."""
    bad, look, o, free = [], [], Odds(d), "odds" in d.get("asked", {})
    n, crew, fight = len(asks(d)), d["tuned_for"], d["rules"]["win"]["by"] in ("score", "team")
    each, right, far = o.rate(crew)
    solo = o.rate(1)[0]
    spots = range(max(len(b["lands"]) for b in d["boards"].values()))
    lazy = max(o.rate(1, how)[0] for how in ("guess", *spots))
    tell = [f"모의(아는 비율은 짐작): {crew}명이 할 때 한 사람이 이길 확률 {each:.0%}, 혼자 할 때 {solo:.0%}, 아무 데나 서서 이길 확률 {lazy:.0%}, 한 사람이 {n}문제에서 평균 {right:.1f}개 맞히고 차례의 {far:.0%} 까지 감"]
    lo, hi = BANDS[d["difficulty"]]
    if not fight and not lo <= each <= hi and not free:      # 겨루는 판은 누군가는 이기므로 확률로 난이도를 말할 수 없다
        bad.append(f"difficulty: {d['difficulty']} 이라고 했는데 {crew}명이 할 때 한 사람이 이길 확률이 {each:.0%} 입니다({lo:.0%}~{hi:.0%}). difficulty 를 바꾸거나 lives, goal, misses, 문제의 level 을 고치세요")
    if lazy > .25 and not free:
        (look if fight else bad).append(f"rules: 문제를 안 읽고 아무 데나 서 있어도 {lazy:.0%} 로 이깁니다(25% 이하). 넘겨야 할 수를 올리거나 땅을 늘리세요")
    if far < .35:
        look.append(f"rules.lives: {crew}명이 하면 평균 차례의 {far:.0%} 에서 끝납니다. 뒤에 쓴 문제를 거의 못 봅니다")
    long, fair = streaks(d)
    if long > max(.15, fair + .1):
        look.append(f"questions: 같은 답이 다섯 번 넘게 이어지는 판이 {long:.0%} 입니다(고르게 섞으면 {fair:.0%}). 묶음마다 답을 섞거나 rules.same 을 적으세요")
    return bad, look, tell


# --- 닮았나 ---

def likeness(d, other, name) -> list[str]:
    bad = []
    if "similar" in d.get("asked", {}):
        return bad
    near = [(q["id"], x["id"]) for q in d["questions"] for x in other["questions"]
            if q["ask"].strip() == x["ask"].strip() and q.get("picks") == x.get("picks") and q.get("show") == x.get("show") or alike(q["ask"], x["ask"]) > .75 and not q.get("show")]
    if len(near) > max(1, len(d["questions"]) * .03):
        bad.append(f"questions: {name} 과 같은 문제가 {len(near)}개입니다({', '.join(a for a, _ in near[:6])}). 새로 쓰세요")
    kind = lambda x: [next((k for k in ("draw", "ask", "vote", "break") if k in s)) + "".join(k for k in ("worth", "safe", "revive") if s.get(k)) for s in x["course"]]
    rects = lambda x: {tuple(map(round, z["box"])) for b in x["boards"].values() for z in b["lands"]}
    traits = {"이기는 법": d["rules"]["win"]["by"] == other["rules"]["win"]["by"], "차례": kind(d) == kind(other),
              "무대": len(rects(d) & rects(other)) * 2 > len(rects(d)), "규칙": {k: v for k, v in d["rules"].items()} == {k: v for k, v in other["rules"].items()},
              "유닛": d["runner"] == other["runner"], "타일셋": d["map"]["tileset"] == other["map"]["tileset"], "빠르기": d["pace"] == other["pace"]}
    same = [k for k, v in traits.items() if v]
    if traits["무대"] and len(same) >= 3 or len(same) >= 5:
        bad.append(f"{name} 과 {', '.join(same)} 이 같습니다. 문제만 바꾼 맵입니다. 무대와 차례, 겨루는 법을 새로 정하세요")
    return bad
