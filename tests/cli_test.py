#!/usr/bin/env python3
"""splash-cli 와 tools/mapgen/scmap.py 를 실제로 두드려 보는 테스트.

맵 파일 없이 돈다. 빈 맵을 만들어 CHK 바이트를 손질해, 실제 맵에서 겪은
꼴을 그대로 흉내 낸다. 트리거 컴파일은 설치본의 자료가 있어야 하므로
SC_INSTALL 이 없으면 그 검사만 건너뛴다.

    SPLASH_CLI=build/src/cli/splash-cli python3 tests/cli_test.py
"""
import os
import re
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "mapgen"))
sys.path.append(os.path.join(ROOT, ".agents", "skills", "starcraft-map-usemap", "scripts"))

import scmap  # noqa: E402

CLI = scmap.find_cli()

SET_TO, ADD = 7, 8
CONDITION_DEATHS, ACTION_SET_DEATHS = 15, 45


def run(*args):
    proc = subprocess.run([CLI, *args], capture_output=True, timeout=120)
    return (proc.returncode, proc.stdout.decode("utf-8", "replace"),
            proc.stderr.decode("utf-8", "replace"))


def section(name, body, size=None):
    return name + struct.pack("<i", len(body) if size is None else size) + body


def split_sections(chk):
    out, at = [], 0
    while at + 8 <= len(chk):
        size = struct.unpack_from("<i", chk, at + 4)[0]
        out.append((chk[at:at + 4], chk[at + 8:at + 8 + size]))
        at += 8 + size
    return out


def trigger(conditions=(), actions=()):
    """(플레이어, 유닛, 수) 로 Deaths 조건과 Set Deaths 동작을 담은 트리거."""
    out = bytearray(2400)
    for i, (player, unit, amount) in enumerate(conditions):
        struct.pack_into("<IIIHBBBBH", out, i * 20,
                         0, player, amount, unit, 0, CONDITION_DEATHS, 0, 0, 0)
    for i, (player, unit, amount) in enumerate(actions):
        struct.pack_into("<IIIIIIHBBBBH", out, 320 + i * 32,
                         0, 0, 0, 0, player, amount, unit,
                         ACTION_SET_DEATHS, ADD, 0, 0, 0)
    out[320 + 64 * 32 + 4] = 1  # 플레이어 1 이 실행한다
    return bytes(out)


class CliCase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory(prefix="splash-cli-test-")
        self.addCleanup(self._dir.cleanup)
        self.dir = self._dir.name

    def path(self, *parts):
        full = os.path.join(self.dir, *parts)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        return full

    def new_map(self, name="map.scx"):
        path = self.path(name)
        code, out, err = run("new", path, "64", "64", "4")
        self.assertEqual(code, 0, out + err)
        return path

    def base_chk(self):
        path = self.path("base.chk")
        code, out, err = run("chk", self.new_map("base.scx"), path)
        self.assertEqual(code, 0, out + err)
        with open(path, "rb") as f:
            return split_sections(f.read())

    def write_chk(self, sections, tail=b"", name="made.chk"):
        path = self.path(name)
        with open(path, "wb") as f:
            f.write(b"".join(section(n, b) for n, b in sections) + tail)
        return path


class EudOutOfRangeUnits(CliCase):
    """유닛 번호가 표 밖이면 플레이어가 작아도 메모리를 건드린다."""

    def with_triggers(self, *triggers):
        kept = [(n, b) for n, b in self.base_chk() if n != b"TRIG"]
        return self.write_chk(kept + [(b"TRIG", b"".join(triggers))])

    def test_out_of_range_unit_is_listed(self):
        path = self.with_triggers(trigger(
            conditions=[(0, 18595, 1)],
            actions=[(7, 18595, 64), (0, 0, 1), (227, 227, 1)]))
        code, out, _ = run("eud", "list", path)
        self.assertEqual(code, 0)
        self.assertIn("EUD 3군데", out)
        # 0x58A364 + 4 * (18595 * 12 + 7)
        self.assertIn("0x%08X" % (0x58A364 + 4 * (18595 * 12 + 7)), out)
        self.assertIn("0x%08X" % (0x58A364 + 4 * (227 * 12 + 227)), out)

        _, out, _ = run("eud", "check", path)
        self.assertNotIn("EUD 를 쓰지 않는 맵", out)
        self.assertRegex(out, r"모두\s+: 3군데")

    def test_player_group_address_is_not_claimed(self):
        # Current Player(13) 는 실행하는 플레이어에 따라 주소가 달라진다.
        path = self.with_triggers(trigger(actions=[(13, 18595, 64)]))
        _, out, _ = run("eud", "list", path)
        self.assertIn("EUD 1군데", out)
        self.assertIn("Current Player", out)
        self.assertIn("실행하는 플레이어", out)
        _, out, _ = run("eud", "check", path)
        self.assertRegex(out, r"플레이어에 따라 달라지는 자리\s*: 1")

    def test_ordinary_deaths_are_not_eud(self):
        path = self.with_triggers(trigger(
            conditions=[(13, 227, 1)], actions=[(11, 0, 1), (17, 100, 1)]))
        _, out, _ = run("eud", "list", path)
        self.assertIn("EUD 로 쓰이는 조건·동작이 없습니다", out)
        self.assertNotIn("유닛 묶음", out)

    def test_unit_groups_are_told_apart(self):
        # 229~232 는 편집기에서 이름으로 고르는 묶음이라 EUD 로 세지 않되,
        # 있다는 것은 알린다.
        path = self.with_triggers(trigger(
            conditions=[(11, 231, 1)], actions=[(11, 231, 0)]))
        for command in ("list", "check"):
            _, out, _ = run("eud", command, path)
            self.assertRegex(out, r"유닛 묶음.*2군데", command)


class ProtectionTraces(CliCase):
    def info(self, path):
        code, out, err = run("info", path)
        self.assertEqual(code, 0, err)
        code, other, err = run("map", "info", path)
        self.assertEqual(code, 0, err)
        pick = lambda text: text[text.index("보호 흔적"):] if "보호 흔적" in text else ""
        self.assertIn("보호 흔적", out)
        self.assertIn("보호 흔적", other)
        return pick(out)

    def test_clean_map_has_none(self):
        self.assertRegex(self.info(self.new_map()), r"보호 흔적 : 없음")

    def test_missing_sections(self):
        gone = {b"IOWN", b"ISOM", b"TILE", b"SWNM"}
        path = self.write_chk([s for s in self.base_chk() if s[0] not in gone])
        out = self.info(path)
        for name in gone:
            self.assertIn(name.decode(), out)

    def test_fake_names_and_duplicates(self):
        sections = self.base_chk()
        mtxm = next(b for n, b in sections if n == b"MTXM")
        sections = [(b"TlLE", b"\0" * 8), (b"MTXM", b"\0"),
                    (b"STR ", b"\0"), (b"\x00\x93IL", b"")] + sections
        out = self.info(self.write_chk(sections))
        self.assertIn("TlLE", out)
        self.assertIn("\\x00\\x93IL", out)
        self.assertRegex(out, r"MTXM.*2")
        self.assertRegex(out, r"STR.*2")
        self.assertEqual(len(mtxm), 64 * 64 * 2)

    def test_overlong_tail(self):
        path = self.write_chk(self.base_chk(),
                              tail=section(b"CMP ", b"\0" * 9, 1969382724))
        self.assertIn("1969382724", self.info(path))

    def test_wording_does_not_conclude(self):
        path = self.write_chk([s for s in self.base_chk() if s[0] != b"IOWN"])
        self.assertIn("흔적만으로", self.info(path))


class ScmapUnits(CliCase):
    def test_invincible_units_are_listed(self):
        cli = scmap.Cli(self.new_map())
        cli.edit("unit", "place", cli.path, "106", "320", "320", "--owner", "1")
        cli.edit("unit", "place", cli.path, "176", "640", "640", "--owner", "12")
        before = cli.units()
        self.assertEqual(len(before), 2)
        cli.edit("unit", "set", cli.path, "0", "--invincible", "on")
        cli.edit("unit", "set", cli.path, "1", "--resource", "1500",
                 "--invincible", "on")
        after = cli.units()
        self.assertEqual([u["type"] for u in after], [106, 176])
        self.assertEqual(after[0]["type_name"], before[0]["type_name"])
        self.assertEqual(after[1]["resource"], 1500)


class RoundtripTempFile(CliCase):
    def test_same_name_maps_do_not_share_a_file(self):
        saved = []
        for folder in ("a", "b"):
            path = self.new_map(os.path.join(folder, "same.scx"))
            code, out, err = run("roundtrip", path)
            self.assertEqual(code, 0, out + err)
            saved.append(re.search(r"-> 저장: (.+)", out).group(1))
        self.assertNotEqual(saved[0], saved[1])
        for path in saved:
            self.assertTrue(path.endswith(".scx"))
            self.assertFalse(os.path.exists(path), "임시 파일이 남았다")


def install_or_none():
    try:
        return scmap.find_install()
    except scmap.CliError:
        return None


@unittest.skipUnless(install_or_none(), "SC_INSTALL 이 없다")
class TriggerApplyDiagnosis(CliCase):
    def apply(self, text, force="Raiders"):
        path = self.new_map()
        code, out, err = run("force", "set", path, "1", "--name", force, "--in-place")
        self.assertEqual(code, 0, out + err)
        source = self.path("t.txt")
        with open(source, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        return run("trigger", "apply", path, source,
                   "--install", install_or_none(), "-o", self.path("out.scx"))

    def body(self, owner='"Player 1"', condition="Always();", action="Preserve Trigger();"):
        return ("// 머리말\r\nTrigger(" + owner + "){\r\nConditions:\r\n\t" + condition +
                "\r\n\r\nActions:\r\n\tDisplay Text Message(Always Display, \"가\r\n나\");"
                "\r\n\t" + action + "\r\n}\r\n")

    def test_matching_force_name_compiles(self):
        code, out, err = self.apply(self.body(
            action='Set Deaths("Raiders", "Terran Marine", Set To, 1);'))
        self.assertEqual(code, 0, out + err)

    def test_wrong_force_name_is_named(self):
        cases = {
            2: self.body(owner='"Player 1", "Alliance"'),
            4: self.body(condition='Deaths("Alliance", "Terran Marine", At least, 1);'),
            # 문자열 안의 줄바꿈까지 세어 원문의 줄 번호를 말해야 한다.
            9: self.body(action='Set Deaths("Alliance", "Terran Marine", Set To, 1);'),
        }
        for line, text in cases.items():
            with self.subTest(line=line):
                code, _, err = self.apply(text)
                self.assertNotEqual(code, 0)
                self.assertIn("%d번째 줄" % line, err)
                self.assertIn('"Alliance"', err)
                self.assertIn('"Raiders"', err)  # 이 맵에 있는 세력 이름

    def test_korean_force_name_survives(self):
        code, _, err = self.apply(self.body(
            action='Set Deaths("동맹군", "Terran Marine", Set To, 1);'), force="연합")
        self.assertNotEqual(code, 0)
        self.assertIn('"동맹군"', err)
        self.assertIn('"연합"', err)

    def test_other_names_are_named_too(self):
        code, _, err = self.apply(self.body(
            action='Create Unit("Player 1", "Terran Marine", 1, "없는 곳");'))
        self.assertNotEqual(code, 0)
        self.assertIn("9번째 줄", err)
        self.assertIn('"없는 곳"', err)

    def test_spaced_switch_names_keep_their_number(self):
        # 앞에 읽은 긴 번호의 찌꺼기가 뒤의 짧은 번호에 붙던 버그.
        order = [n for pair in zip(range(256, 128, -1), range(1, 129)) for n in pair]
        text = "".join(self.body(condition='Switch("Switch %d", set);' % n,
                                 action='Set Switch("switch %d", set);' % n)
                       for n in order).replace("가", 'Switch 1, (\\"Switch 8\\")')
        code, out, err = self.apply(text)
        self.assertEqual(code, 0, out + err)
        made = self.path("made.chk")
        code, out, err = run("chk", self.path("out.scx"), made)
        self.assertEqual(code, 0, out + err)
        with open(made, "rb") as f:
            trig = dict(split_sections(f.read()))[b"TRIG"]
        self.assertEqual(len(trig), 2400 * len(order))
        # 조건은 16번째 바이트, 동작은 20~23번째 바이트에 0 부터 센 번호를 적는다.
        self.assertEqual([trig[2400 * i + 16] + 1 for i in range(len(order))], order)
        self.assertEqual([trig[2400 * i + 320 + 32 + 20] + 1 for i in range(len(order))], order)

    def test_unit_that_does_not_fit_is_found_and_moved(self):
        # 자리 가운데가 비어도 몸이 벽이나 맵 끝에 닿으면 게임은 유닛을 안 만든다.
        import spawn_spots
        text = "".join(self.body(action='Create Unit("Player 1", "%s", 1, "%s");' % row) for row in (
            ("Zerg Ultralisk", "corner"), ("Terran Wraith", "sky"), ("Zerg Ultralisk", "open")))
        path, source = self.new_map(), self.path("t.txt")
        code, out, err = run("terrain", "fill", path, "0", "0", "64", "64", "0x20", "--in-place")     # 걸을 수 있는 흙
        self.assertEqual(code, 0, out + err)
        for name, x, y in (("corner", 0, 0), ("sky", 0, 0), ("open", 640, 640)):
            code, out, err = run("location", "add", path, *map(str, (x, y, x + 32, y + 32)), "--name", name, "--in-place")
            self.assertEqual(code, 0, out + err)
        with open(source, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        made = self.path("out.scx")
        code, out, err = run("trigger", "apply", path, source, "--install", install_or_none(), "-o", made)
        self.assertEqual(code, 0, out + err)
        found = spawn_spots.find(made)
        self.assertEqual([(k["name"], k["units"]) for k in found], [("corner", ["Zerg Ultralisk"])])
        self.assertEqual(len(spawn_spots.nudge(made)), 1)
        self.assertEqual(spawn_spots.find(made), [])


class NewMap(CliCase):
    def test_unexplored_ground_starts_black(self):
        # 가리개가 0 이면 안 가 본 곳의 지형이 처음부터 미니맵에 다 보인다.
        self.assertEqual(dict(self.base_chk())[b"MASK"], b"\xff" * (64 * 64))


class UnitPresets(CliCase):
    """프리셋(CUWP) 한 자리: 상태 유효, 값 유효, 소유자, 체력, 방패, 마나, 자원, 격납고, 상태, 나머지."""
    ROW = struct.Struct("<HHBBBBIHHI")

    def preset(self, row, *options):
        sections = self.base_chk()
        body = bytearray(20 * 64)
        self.ROW.pack_into(body, 20, *row)
        sections = [(n, b) for n, b in sections if n != b"UPRP"] + [(b"UPRP", bytes(body))]
        made, out_map, chk = self.write_chk(sections), self.path("out.scx"), self.path("out.chk")
        code, out, err = run("preset", "set", made, "1", *options, "-o", out_map)
        self.assertEqual(code, 0, out + err)
        code, _, err = run("chk", out_map, chk)
        self.assertEqual(code, 0, err)
        with open(chk, "rb") as f:
            after = dict(split_sections(f.read()))[b"UPRP"]
        self.assertEqual(after[:20] + after[40:], bytes(20 * 63))     # 다른 자리는 그대로
        return self.ROW.unpack_from(after, 20), out

    def test_state_is_marked_valid(self):
        for i, option in enumerate(("--cloaked", "--burrowed", "--lifted", "--hallucinated", "--invincible")):
            row, _ = self.preset((0,) * 10, option, "on")
            self.assertEqual((row[0], row[8]), (1 << i, 1 << i), option)

    def test_other_bits_survive(self):
        # 체력만 바꿨는데 무적의 유효 표시와 뜻을 모르는 비트가 지워지던 일이 있었다.
        before = (0x8018, 0x4002, 255, 100, 100, 100, 7, 3, 0x2010, 0x12345678)
        row, _ = self.preset(before, "--hp", "77")
        self.assertEqual(row, before[:3] + (77,) + before[4:])

    def test_turning_off_keeps_valid(self):
        row, _ = self.preset((0x18, 0, 0, 100, 100, 100, 0, 0, 0x10, 0), "--invincible", "off")
        self.assertEqual((row[0], row[8]), (0x18, 0))

    def test_same_value_repairs_missing_valid(self):
        row, out = self.preset((0, 0, 0, 100, 100, 100, 0, 0, 0x10, 0), "--invincible", "on")
        self.assertEqual((row[0], row[8]), (0x10, 0x10), out)

    def test_clear_empties_everything_known(self):
        row, _ = self.preset((0x18, 2, 0, 50, 100, 100, 0, 0, 0x10, 9), "--clear")
        self.assertEqual((row[0], row[1], row[8], row[9]), (0, 0, 0, 0))


if __name__ == "__main__":
    unittest.main()
