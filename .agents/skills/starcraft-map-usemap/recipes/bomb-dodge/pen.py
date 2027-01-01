"""트리거를 글로 적는 것 가운데 어느 놀이에서나 함께 쓰는 것."""
from __future__ import annotations

import boss

CLOCK, BOMBER = "Player 7", "Player 8"
ME, AGAIN = '"Current Player"', "Preserve Trigger()"
# 맵에 나오지 않는 유닛의 죽음 수를 셈에 쓴다. 사람마다 다른 값은 그 사람 칸에, 판 전체의 값은 P7 칸에 둔다.
IDLE, FRESH, TOLD = "Psi Disrupter", "Ion Cannon", "Khaydarin Crystal Formation"
SWAP = "Protoss Marker"         # 선택 항목 eud_speed: 1 이면 살아 있는 유닛을 새 빠르기로 바꿔 줘야 한다
HOLD = "Zerg Marker"            # 다음 안전지대에 닿아 기다리는 중. 경주에서는 지금 스테이지
HOME, WON = "Terran Marker", "Zerg Flag Beacon"     # 경주: 죽으면 돌아갈 스테이지, 끝에 먼저 닿았다
HERE, LATE, ALL = "Zerg Marker", "Terran Marker", "Zerg Flag Beacon"        # P7: 이번 판정에 센 도착한 사람, 오는 중인 사람, 판에 있는 사람
READY, CLEARED, FAILED, FIRST = "Switch121", "Switch122", "Switch123", "Switch124"     # 넘어갈 수 있다, 다 깼다, 졌다, 이번 구간에 누가 먼저 닿았다


def quote(text: str) -> str:
    out = "".join({"\\": "\\\\", '"': '\\"', "\n": "\\r\\n"}.get(c, c if c >= " " else f"\\x{ord(c):02X}")
                  for c in text)
    return f'"{out}"'


def trigger(owners, conditions: list[str], actions: list[str]) -> str:
    names = ",".join(quote(o) for o in ([owners] if isinstance(owners, str) else owners))
    return (f"Trigger({names}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in actions) + "}")


def mark(unit: str, value: int, who: str = ME, how: str = "Set To") -> str:
    return f'Set Deaths({who}, "{unit}", {how}, {value})'


def marked(unit: str, value: int, who: str = ME, how: str = "Exactly") -> str:
    return f'Deaths({who}, "{unit}", {how}, {value})'


def on(switch: str) -> str:
    return f'Switch("{switch}", set)'


def off(switch: str) -> str:
    return f'Switch("{switch}", not set)'


def flip(switch: str, how: str) -> str:
    return f'Set Switch("{switch}", {how})'


P7 = quote(CLOCK)


class Pen:
    """설계 하나의 트리거를 모으며, 자주 쓰는 조건과 액션을 글로 준다."""

    def __init__(self, d):
        self.d, self.out, self.last = d, [], len(d.steps)
        self.people = [f"Player {n}" for n in range(1, d.players + 1)]
        self.team = quote(d.text["force_players"])
        # 비콘에서 유닛이 바뀌는 맵은 종류를 가리지 않고 센다. 사람에게는 조종 유닛과 Map Revealer 뿐이고 Map Revealer 는 Men 이 아니다
        self.kind = '"Men"' if d.mixed else quote(d.units["runner"])
        self.dead = f"Command({ME}, {self.kind}, Exactly, 0)"
        self.alive = f"Command({ME}, {self.kind}, At least, 1)"

    def add(self, owners, conditions: list[str], actions: list[str], name: str) -> None:
        self.out.append(trigger(owners, conditions, [*actions, f'Comment("{name}")']))

    def show(self, text: str, sound: str = "") -> list[str]:
        path = self.d.raw.get("sounds", {}).get(sound)
        return [f"Display Text Message(Always Display, {quote(text)})"] + ([f"Play WAV({quote(path)}, 0)"] if path else [])

    def say(self, key: str, **values) -> list[str]:
        return self.show(self.d.text[key].format(**values), {"wait": "arrive", "first": "arrive", "timeup": "lose"}.get(key, key))

    def tell(self, one: dict, key: str) -> list[str]:
        """보스 이야기."""
        return self.show(one["text"][key].format(name=one["text"]["name"]))

    def spot(self, n: int) -> str:
        """n 스테이지 입구의 로케이션. 마지막 다음 번호는 도착점이다."""
        return "goal" if n > self.last else f"entry {n}"

    def at(self, where: str, who: str = ME) -> str:
        return f'Bring({who}, {self.kind}, "{where}", At least, 1)'

    def make(self, n: int, count: int) -> list[str]:
        """n 스테이지의 조종 유닛을 그 입구에 만든다."""
        return [f'Create Unit({ME}, {quote(self.d.runner(n))}, {count}, "entry {n}")', f'Center View("entry {n}")']

    def see(self, n: int) -> list[str]:
        """안 가 본 곳은 검다. 지금 건널 구간만 밝힌다. 순서를 봐야 하고, 죽은 사람도 구경해야 한다."""
        if self.d.raw.get("reveal", {}).get("how") == "all":
            return []
        spots = [self.spot(n + 1), f"entry {n}", *(f"eye {n}-{k}" for k in range(1, len(self.d.eyes(n)) - 1))]
        return [f'Remove Unit({ME}, "Map Revealer")', *(f'Create Unit({ME}, "Map Revealer", 1, "{s}")' for s in spots)]

    def score(self, board: str, how: str, value: int) -> list[str]:
        """점수판이 이것을 세는 맵이면 그 액션."""
        return [f"Set Score({ME}, {how}, {value}, Custom)"] if self.d.raw.get("board") == board else []

    def slain(self, n: int) -> list[str]:
        """보스가 있는 스테이지면, 보스를 잡았다는 조건."""
        return [on(self.boss_switches(n)[1])] if n in self.d.bosses else []

    def boss_switches(self, n: int) -> tuple[str, str]:
        """(보스가 나왔다, 보스를 잡았다)"""
        i = sorted(self.d.bosses).index(n)
        return f"Switch{111 + 2 * i}", f"Switch{112 + 2 * i}"


def boss_percent(one: dict, people: int) -> int:
    return boss.shown(one["hp"], people)[0]
