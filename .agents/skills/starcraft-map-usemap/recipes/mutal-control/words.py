"""맵에 보이는 글. 글은 모두 설계의 text.json 에서 온다. 여기에는 칸의 설명과 검사만 있다."""
from __future__ import annotations

import json
import os
import re
import string

import rules

HERE = os.path.dirname(os.path.realpath(__file__))
# 칸: (언제 나오나, 무엇을 적나, 길이, 더 쓸 수 있는 자리표)
SLOTS = {
    "title": ("방 목록", "맵 제목", 40, ()),
    "description": ("대기실", "무엇을 하는 맵인지. 두세 줄", 160, ()),
    "objectives": ("임무 목표 창(F10 메뉴)", "이기는 조건, 지는 조건, 숫자 추첨, 업그레이드, 포기 버튼, 뭉치는 법", 700, ()),
    "force_players": ("대기실·동맹 창", "사람 세력 이름", 20, ()),
    "force_props": ("대기실·동맹 창", "소품 세력 이름", 20, ()),
    "force_foes": ("대기실·동맹 창", "적 세력 이름", 20, ()),
    "give_up_name": ("둥지에서 애벌레를 고르면 뜨는 버튼", "누르면 이번 단계를 포기한다는 것", 24, ()),
    "board_stage": ("순위표", "지금 단계. 몇 단계까지인지도", 24, ()),
    "board_lives": ("순위표", "남은 목숨", 24, ()),
    "board_minerals": ("순위표", "모은 미네랄", 24, ()),
    "intro": ("맵을 시작하자마자", "지금 무엇을 하면 되는지 한두 줄", 140, ()),
    "upgrade_ready": ("추첨 직전, 미네랄이 있을 때", "어디서 업그레이드하는지", 60, ()),
    "spin": ("추첨 중 숫자가 바뀔 때마다", "숫자 하나. 짧을수록 좋다", 40, ("number",)),
    "draw": ("숫자가 멈췄을 때", "번호, 나올 적, 어떻게 잡나", 160, ("number", "title", "tip")),
    "draw_boss": ("맨 위 번호가 나왔을 때", "보스가 나온다는 것과 조심할 것", 160, ("number", "title", "tip")),
    "stars": ("번호만큼 별이 쌓일 때", "모은 별과 채워야 할 별", 40, ("stars",)),
    "gift": ("0번이 나왔을 때", "싸우지 않고 하나 받는다는 것", 60, ()),
    "gain_ore": ("미네랄을 받을 때마다", "미네랄 몇을 받았다는 것", 60, ("count",)),
    "gain_life": ("목숨을 받을 때마다", "목숨 몇을 받았다는 것", 60, ("count",)),
    "gain_squad": ("편대가 늘 때마다", "편대가 몇 늘었다는 것", 60, ("count",)),
    "start": ("편대와 적이 나올 때", "시작 알림", 60, ()),
    "summon": ("보스가 부하를 부를 때", "부하가 늘었다는 것", 60, ()),
    "strike": ("폭격 자리가 찍힐 때", "지금 자리를 옮기라는 것", 60, ()),
    "shield": ("보스가 잠깐 안 맞을 때", "지금은 때려도 소용없다는 것", 60, ()),
    "wave": ("싸우는 중에 적이 더 올 때", "적이 더 온다는 것", 60, ()),
    "left": ("버티기나 제한 시간이 있는 단계에서 10초마다", "몇 초 남았는지", 40, ("seconds",)),
    "late": ("제한 시간을 넘겼을 때", "시간이 다 돼 졌다는 것", 60, ()),
    "won": ("적을 다 잡았을 때", "다음 단계로 간다는 것", 60, ()),
    "won_boss": ("보스를 잡았을 때", "보스를 잡았다는 것", 60, ()),
    "lost": ("편대가 전멸했을 때", "목숨이 하나 줄었다는 것", 60, ()),
    "give_up": ("포기 버튼을 눌렀을 때", "이번 단계를 포기했다는 것", 60, ()),
    "trespass": ("남의 싸움터로 넘어갔을 때", "제자리로 돌려보냈다는 것", 60, ()),
    "champion": ("목표 단계를 채웠을 때", "이겼다는 것", 60, ()),
    "survivor": ("나만 남았을 때", "다른 사람이 다 떨어져 이겼다는 것", 60, ()),
    "beaten": ("다른 사람이 먼저 다 깼을 때", "누가 먼저 깨서 졌다는 것", 60, ()),
    "waiting": ("나는 다 깼고 남은 사람이 있을 때", "다른 사람이 끝나기를 기다린다는 것", 60, ()),
    "defeat": ("목숨을 다 썼을 때", "졌다는 것", 60, ()),
}
ENGLISH = re.compile(r"[A-Z][A-Za-z/ ]+ \([A-Z][A-Za-z ]*\)|\b(Terran|Zerg|Protoss) [A-Z][a-z]+")     # 데이터 이름 그대로인 유닛
# 게임 안 글에 쓰는 색. 2 기본, 3 노랑(제목·할 일), 4 흰색(이름·숫자), 6 빨강(위험·실패), 7 초록(획득·승리)
COLORS = {"\x02", "\x03", "\x04", "\x06", "\x07"}
LOBBY = {"title", "description", "force_players", "force_props", "force_foes", "give_up_name"}     # 색 표가 다른 화면
WANT = {**dict.fromkeys(("gain_ore", "gain_life", "gain_squad", "won", "won_boss", "champion", "survivor"), {"\x07": "초록(\\u0007)"}),
        **dict.fromkeys(("draw_boss", "summon", "strike", "wave", "lost", "late", "give_up", "beaten", "defeat"), {"\x06": "빨강(\\u0006)"}),
        "objectives": {"\x03": "제목에 노랑(\\u0003)", "\x07": "이기는 조건에 초록(\\u0007)", "\x06": "지는 조건에 빨강(\\u0006)"}}


def needed(game: dict) -> list[str]:
    """이 설계가 쓰는 글 칸. 나머지는 적지 않아도 된다."""
    rule, listed = game["rules"], isinstance(game["rules"]["order"], list)
    rows = rules.fights(game)
    tricks = {k["kind"] for b in game["bosses"] for k in b["gimmicks"]}
    gains = {k for f in rows for k in f["reward"]} | ({"ore"} if game["stars"] and not listed else set())
    gift = game["gift"] if not listed else None
    gains |= {g["give"] for g in gift["rewards"]} if gift else set()
    want = {"gain_" + k for k in gains} | {"board_" + k for k in rule["board"]}
    for key, on in (("spin", rule["spin"] != "none"), ("draw_boss", game["bosses"]), ("won_boss", game["bosses"]), ("stars", game["stars"] and not listed),
                    ("gift", gift), ("upgrade_ready", game["upgrades"]), ("summon", "summon" in tricks), ("strike", "strike" in tricks), ("shield", "shield" in tricks),
                    ("wave", any(f["waves"] for f in rows)), ("left", any(f["limit"] or f["win"]["kind"] == "survive" for f in rows)), ("late", any(f["limit"] for f in rows)),
                    ("give_up", rule["give_up"]), ("give_up_name", rule["give_up"]), ("trespass", game["players"] > 1),
                    ("survivor", rule["finish"] == "first" and rule["last_one"] == "win" and game["players"] > 1), ("beaten", rule["finish"] == "first" and game["players"] > 1),
                    ("waiting", rule["finish"] == "all" and game["players"] > 1)):
        want |= {key} if on else set()
    always = {"title", "description", "objectives", "force_players", "force_props", "force_foes", "intro", "draw", "start", "won", "lost", "champion", "defeat"}
    return [k for k in SLOTS if k in want | always]


GROUPS = ("levels", "bosses", "unit_names", "extra")
STIFF = {r"[가-힣]\((을|를|이|가|은|는|와|과|로|으로)\)": "조사를 괄호로 적었습니다. {wing:을/를} 처럼 적으세요",
         r"당신|하십시오|시겠습니까|되어집니다|에 의해": "번역투입니다. 스타 하는 사람이 하는 말로 바꾸세요"}


class Word(str):
    """자리표에 들어가는 말. {wing:을/를} 처럼 적으면 받침을 보고 조사를 골라 붙인다."""

    def __format__(self, spec: str) -> str:
        if "/" not in spec:
            return str(self)
        closed, opened = spec.split("/", 1)
        last = next((c for c in reversed(self) if c.isalnum()), "")
        tail = (ord(last) - 0xAC00) % 28 if "가" <= last <= "힣" else {
            "0": 21, "1": 8, "3": 16, "6": 1, "7": 8, "8": 8}.get(last, 0)
        if closed == "으로" and tail == 8:   # 서울로, 7로
            tail = 0
        return str(self) + (closed if tail else opened)


def plain(text: str) -> str:
    """색 글자를 걷어 낸 글."""
    return "".join(c for c in text if c == "\n" or ord(c) >= 32)


def nicknames() -> dict[str, str]:
    """유닛의 영어 이름 → 유저가 부르는 이름."""
    with open(os.path.join(HERE, "data", "unit-names.json"), encoding="utf-8") as f:
        return json.load(f)


class Text:
    """설계의 글을 꺼내고 자리표를 채운다. 맵에 보이는 글은 모두 여기를 지난다."""

    def __init__(self, data: dict, game: dict):
        self.data, self.game = data, game
        nick = nicknames()
        self.fixed = {r: data.get("unit_names", {}).get(r) or nick.get(s["unit"]) or s["unit"]
                      for r, s in game["roles"].items()}
        self.fixed |= {"goal": game["goal"], "players": game["players"], "squad": game["squad"][0][1], "lives": game["lives"],
                       "lives_cap": game["rules"]["lives_cap"] or 0, "boss_from": game["rules"]["boss_from"] or 0, "stars_max": game["stars"],
                       "top": len(game["levels"]) + bool(game["bosses"]), "price": (game["upgrades"] or {}).get("cost", 0)}

    def _fill(self, text: str, where: str, **kw) -> str:
        table = {k: Word(v) for k, v in {**self.fixed, **kw}.items()}
        for _lit, field, _spec, _conv in string.Formatter().parse(text):
            if field is not None and field not in table:
                raise ValueError(f"글 {where} 에 모르는 자리표가 있습니다: {{{field}}}. 쓸 수 있는 것: {', '.join(sorted(table))}")
        return text.format(**table)

    def __call__(self, key: str, **kw) -> str:
        return self._fill(self.data[key], key, **kw)

    def entry(self, group: str, name: str) -> dict:
        """단계나 보스 하나의 이름과 도움말."""
        got = self.data[group][name]
        return {k: self._fill(got[k], f"{group}.{name}.{k}") for k in ("title", "tip")}

    def extra(self) -> dict:
        """얹는 트리거가 {{text:이름}} 으로 부르는 글."""
        return {k: self._fill(v, f"extra.{k}") for k, v in self.data.get("extra", {}).items()}

    def briefing(self) -> list[str]:
        return [self._fill(line, f"briefing[{i}]") for i, line in enumerate(self.data["briefing"])]


def problems(data: dict, game: dict) -> tuple[list, list]:
    """(거절할 것, 알릴 것). 빈 글, 너무 긴 글, 영어 유닛 이름은 거절하고 말투와 색은 알리기만 한다."""
    out, notes, want = [], [], needed(game)
    known = set(SLOTS) | set(GROUPS) | {"briefing"}
    nick, own = nicknames(), data.get("unit_names", {})
    out += [(f"roles.{r}: {s.get('unit')} 을 부르는 이름을 모릅니다", f"text.json 의 unit_names 에 \"{r}\": \"부르는 이름\" 을 적으세요. 안 적으면 영어 이름이 화면에 나옵니다")
            for r, s in game["roles"].items() if not str(own.get(r) or nick.get(s.get("unit"), "")).strip()]
    out += [(f"글에 모르는 칸 {k}", "text.json 에서 지우거나 이름을 고치세요") for k in sorted(set(data) - known)]
    idle = sorted(set(data) & set(SLOTS) - set(want))
    if idle:
        notes.append((f"이 설계에서 안 나오는 글: {', '.join(idle)}", "지워도 됩니다"))
    for key in want:
        when, what, _most, _more = SLOTS[key]
        if not str(data.get(key, "")).strip():
            out.append((f"글 칸 {key} 이 비었습니다", f"{when}에 나옵니다. 적을 것: {what}"))
    if not data.get("briefing") or not 2 <= len(data["briefing"]) <= 5:
        out.append(("글 칸 briefing 은 2~5줄 목록이어야 합니다", "시작 전에 차례로 나옵니다. 할 일, 이기는 법, 조심할 것을 적으세요"))
    for group, items in (("levels", game["levels"]), ("bosses", game["bosses"])):
        have = data.get(group, {})
        out += [(f"글 {group} 에 모르는 {k}", "설계의 id 와 맞추세요") for k in sorted(set(have) - {x["id"] for x in items})]
        out += [(f"글 {group}.{x['id']} 의 {k} 가 비었습니다", "title 은 나오는 적, tip 은 어떻게 잡는지 한 줄")
                for x in items for k in ("title", "tip") if not str(have.get(x["id"], {}).get(k, "")).strip()]
    if out:
        return out, notes
    text = Text(data, game)
    try:
        shown = [(k, text(k, **{m: "적" if m in ("title", "tip") else "10" for m in SLOTS[k][3]}), SLOTS[k][2]) for k in want]
        shown += [(f"{g}.{x['id']}", " ".join(text.entry(g, x["id"]).values()), 110) for g, items in
                  (("levels", game["levels"]), ("bosses", game["bosses"])) for x in items]
        shown += [(f"briefing[{i}]", line, 160) for i, line in enumerate(text.briefing())]
        shown += [(f"extra.{k}", v, 120) for k, v in text.extra().items()]
    except ValueError as e:
        return [(str(e), "자리표 이름을 고치세요")], notes
    for where, line, most in shown:
        if where not in LOBBY and not where.startswith("briefing"):
            odd = sorted({f"\\u{ord(c):04x}" for c in line if ord(c) < 32 and c != "\n"} - {f"\\u{ord(c):04x}" for c in COLORS})
            if odd:
                notes.append((f"글 {where} 에 잘 안 쓰는 색 {', '.join(odd)}", "기본은 \\u0002 \\u0003 \\u0004 \\u0006 \\u0007 입니다. 일부러 고른 색이면 그대로 두세요"))
            lack = [how for code, how in WANT.get(where, {}).items() if code not in line]
            if lack:
                notes.append((f"글 {where} 에 색이 없습니다", f"{', '.join(lack)}을 넣으면 색만 봐도 좋은 일인지 나쁜 일인지 갈립니다"))
        bare = plain(line)
        if len(bare) > most:
            out.append((f"글 {where} 이 {len(bare)}자입니다", f"{most}자 안으로 줄이세요. 싸우면서 읽을 수 있어야 합니다"))
        if ENGLISH.search(bare):
            out.append((f"글 {where}: 영어 유닛 이름 {ENGLISH.search(bare).group()!r}", "유저가 부르는 이름으로 적으세요"))
        for rule, how in STIFF.items():
            if re.search(rule, bare):
                (out if rule.startswith("[가") else notes).append((f"글 {where}: {bare[:30]!r}", how))
    return out, notes


def briefing(text: Text, portrait: str) -> str:
    who = 'Briefing("All players"){\n'
    body = [f'\tShow Portrait("{portrait}", 0);\n']
    for line in text.briefing():
        ms = 3000 + 90 * len(line)          # 글자 수만큼 읽을 시간을 준다
        body.append(f'\tText Message("{rules.esc(line)}", {ms});\n\tWait({ms + 500});\n')
    return rules.SEP.join([f'{who}\tMission Objectives("{rules.esc(text("objectives"))}");\n}}', who + "".join(body) + "}"])
