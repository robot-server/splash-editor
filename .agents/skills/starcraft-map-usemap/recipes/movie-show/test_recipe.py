"""배운 맵 없이 도는 시험. SC_INSTALL 과 SPLASH_CLI 가 필요하다.

  python3 test_recipe.py Script Words     땅을 안 그리는 빠른 것 (몇 초)
  python3 test_recipe.py Maps             예시를 실제로 만들어 저장본을 돌려 본다 (1분쯤)
"""
import copy
import os
import random
import re
import tempfile
import unittest
import wave

import recipe
import script
import show

HERE = os.path.dirname(os.path.realpath(__file__))
NAMES = ("first-day", "post-twelve", "until-dawn")
FILMS = {n: recipe.load(os.path.join(HERE, "examples", n + ".json")) for n in NAMES}


def film(name, **top):
    d = copy.deepcopy(FILMS[name])
    d.update(top)
    return d


HOST = {'how': 'host', 'stage': '대기실', 'unit': 'Protoss Zealot', 'at': '방장', 'button': '시작', 'button_unit': 'Protoss Beacon', 'text': '\x03노란 비콘\x04을 밟으면 영상이 시작됩니다.\n\x02파일런을 부수면 그 자리 사람이 나갑니다.', 'seats': {'unit': 'Protoss Pylon', 'at': ['자리1', '자리2', '자리3', '자리4', '자리5', '자리6'], 'text': '방장이 내보냈습니다.'}}
ROOM = {'box': [84, 42, 24, 16], 'marks': {'방장': [5, 8], '시작': [18, 8], '자리1': [8, 4], '자리2': [11, 4], '자리3': [14, 4], '자리4': [8, 12], '자리5': [11, 12], '자리6': [14, 12]}}
FLOOR = [{'how': 'tile', 'terrain': 'Flagstones', 'stage': '대기실', 'shape': [['b', 0, 0, 24, 16]]}, {'how': 'wall', 'stage': '대기실', 'shape': [['b', 0, 0, 24, 2], ['b', 0, 14, 24, 2], ['b', 0, 0, 2, 16], ['b', 22, 0, 2, 16]]}]


def hosted(name):
    """방장이 비콘을 밟아야 시작하게 바꾼 것. 사용자가 바랄 때만 쓰는 선택이다."""
    d = film(name, start=copy.deepcopy(HOST))
    d["stages"]["대기실"] = copy.deepcopy(ROOM)
    d["map"]["paint"] += copy.deepcopy(FLOOR)
    return d


def scene(d, name):
    return next(s for s in d["scenes"] if s["id"] == name)


def judge(d):
    """(고칠 것을 한 줄로 이은 글, 공연). 길이는 바꾸는 시험이 많아 따로 본다."""
    groups, look, act, _ = recipe.judge(d, close=True, quick=True)
    return "\n".join(x for k, v in groups.items() if k != "길이" for x in v), act, groups.get("길이", [])


class Script(unittest.TestCase):
    """망친 대본은 거절하고 어디를 고칠지 알려 준다."""

    def refused(self, d, *words):
        bad, _act, _len = judge(d)
        for w in words:
            self.assertIn(w, bad)

    def test_examples_pass(self):
        for n in NAMES:
            bad, _act, length = judge(film(n))
            self.assertEqual((n, bad, length), (n, "", []))

    def test_examples_differ(self):
        for a in NAMES:
            for b in NAMES:
                if a != b:
                    self.assertEqual(recipe.likeness(FILMS[a], FILMS[b], b), [])

    def test_copy_is_refused(self):
        self.assertTrue(recipe.likeness(film("first-day", title="다른 제목"), FILMS["first-day"], "first-day"))

    def test_empty(self):
        for k in ("title", "stages", "scenes", "briefing", "minutes"):
            d = film("first-day")
            del d[k]
            self.refused(d, f"설계.{k}: 정하지 않았습니다")

    def test_too_fast_to_read(self):
        d = film("first-day")
        scene(d, "출근")["steps"][1]["hold"] = 1
        self.refused(d, "scenes[출근].steps[2]", "읽기에 1초는 짧습니다")

    def test_long_line(self):
        d = film("first-day")
        scene(d, "출근")["steps"][1].update(tell="가" * 40, hold=8)
        self.refused(d, "한 줄이 80칸")

    def test_off_screen(self):
        d = film("post-twelve")
        scene(d, "안쪽 방")["camera"] = "입구"
        scene(d, "안쪽 방")["steps"].insert(0, {"say": "선임", "text": "여기 있다."})
        scene(d, "안쪽 방")["cast"]["선임"] = "방구석"
        self.refused(d, "화면 밖에서 말합니다")
        d = film("until-dawn")
        scene(d, "세 번째 싸움")["steps"].insert(0, {"kill": "제자"})
        self.refused(d, "화면 밖에서 죽습니다")

    def test_thing_talked_about_is_seen(self):
        """고치가 다섯 개라고 말하면 다섯 개가 다 화면에 있어야 한다."""
        d = film("post-twelve")
        d["stages"]["초소"]["marks"]["고치5"] = [24.5, 19]
        self.refused(d, "지금 이야기하는 고치5 이 화면에 안 보입니다")
        d = film("first-day")
        scene(d, "혼나는 막내")["camera"] = "안쪽"
        self.refused(d, "지금 이야기하는 왼쪽건물 이 화면에 안 보입니다")

    def test_nobody_there(self):
        d = film("first-day")
        scene(d, "출근")["steps"].append({"move": "정찰병", "to": "대장"})
        self.refused(d, "정찰병 이 무대에 없습니다")
        d = film("until-dawn")
        scene(d, "두 번째 싸움")["steps"].append({"say": "사제", "text": "아직 안 죽었어요."})
        self.refused(d, "사제 이 무대에 없습니다")

    def test_loop_and_lost_scene(self):
        d = film("first-day")
        scene(d, "회의")["next"] = "출근"
        self.refused(d, "되돌아가 끝나지 않습니다", "한 번도 안 나오는 장면")

    def test_twins(self):
        d = film("first-day")
        d["cast"]["쌍둥이"] = {**d["cast"]["막내"], "name": "쌍둥이"}
        s = scene(d, "출근")
        s["cast"]["쌍둥이"] = "안쪽"
        self.refused(d, "따로 부를 수 없습니다")

    def test_building_on_actor(self):
        d = film("first-day")
        scene(d, "자리 찾기")["cast"]["대장"] = "왼칸"
        self.refused(d, "대장 이 기지/왼칸 에 서 있어")

    def test_sides(self):
        d = film("first-day")
        d["sides"].append({"name": "구경", "color": "초록빛"})
        self.refused(d, "color(")
        d["sides"][2]["color"] = "주황"
        self.refused(d, "사람 자리를 차지합니다", "세 번째 편이 꼭")
        d = film("post-twelve")                                            # 종족도 같고 싸움도 없는 두 편
        d["cast"]["그것"].update(unit="Terran Goliath")
        self.refused(d, "구경꾼 자리가 하나 줄어듭니다")

    def test_factions_have_own_colors(self):
        """세력이 다르면 색도 다르다."""
        d = film("first-day")
        for c in d["cast"].values():
            c["side"] = "기지"
        d["sides"] = d["sides"][:1]
        self.refused(d, "색이 같습니다")
        d = film("first-day")
        d["sides"][1]["color"] = d["sides"][0]["color"]
        self.refused(d, "color 를 다르게")

    def test_fight_needs_two_sides(self):
        d = film("until-dawn")
        next(x for x in scene(d, "첫 번째 싸움")["steps"] if "fight" in x)["fight"]["b"] = ["노장"]
        self.refused(d, "서로 다른 편")

    def test_minutes(self):
        self.assertTrue(judge(film("first-day", minutes=12))[2])

    def test_sound(self):
        d = film("first-day")
        d["sounds"]["막내네"] = "sound\\Misc\\NoSuch.wav"
        self.refused(d, "설치본에 없습니다")

    def test_black_near_stage(self):
        d = film("first-day")
        d["map"]["black"] = [44, 20]
        self.refused(d, "map.black")

    def test_unknown_keys(self):
        d = film("first-day")
        scene(d, "출근")["steps"][1]["speed"] = 3
        self.refused(d, "tell 에 없는 칸입니다: speed")

    def test_notes_blank_works(self):
        """NOTES 의 빈 틀이 꼴에 맞는다."""
        with open(os.path.join(HERE, "NOTES.md"), encoding="utf-8") as f:
            d = recipe.json.loads(re.search(r"```json\n(.*?)```", f.read(), re.S)[1])
        self.assertEqual(judge(d)[0], "")

    def test_start_critter(self):
        d = hosted("until-dawn")
        d["start"]["unit"] = "Rhynadon (Badlands Critter)"
        self.refused(d, "가만히 서 있는 유닛")

    def test_no_text_in_code(self):
        """글에 모두 표시를 붙이면 화면에 나오는 한글에 표시 없는 것이 없다."""
        d = hosted("until-dawn")
        for c in d["cast"].values():
            c["name"] = "@" + c["name"]
        for s in d["scenes"]:
            for x in s["steps"]:
                for k in ("text", "tell", "title"):
                    if k in x:
                        x[k] = "@" + x[k]
                for p in x.get("grow", []):
                    p[0] = "@" + p[0]
        d["ending"]["title"] = "@" + d["ending"]["title"]
        d["start"]["text"], d["start"]["seats"]["text"] = "@" + d["start"]["text"], "@" + d["start"]["seats"]["text"]
        _bad, act, _ = judge(d)
        said = re.findall(r'Display Text Message\(Always Display, "(.*)"\);', act.triggers())
        self.assertFalse([t for t in said if re.search("[가-힣]", t) and "@" not in t])


    def test_camera_moves_once(self):
        """시점이 바뀔 때만 한 번 옮긴다. 같은 데를 다시 비추거나 짧은 사이에 거듭 옮기지 않는다."""
        for n in NAMES:
            d = film(n)
            for s in d["scenes"]:                                           # 일부러 흔드는 것은 뺀다
                s["steps"] = [x for x in s["steps"] if "shake" not in x]
            act = judge(d)[1]
            seen = [x for k, x in act.ops if k == "v" and x.startswith("Center View") and script.EYE not in x]
            self.assertFalse([a for a, b in zip(seen, seen[1:]) if a == b])
            self.assertLess(len(act.cams) / (act.now / 60), 6)
            self.assertFalse([b[0] - a[0] for a, b in zip(act.cams, act.cams[1:]) if b[0] - a[0] < 1.5])

    def test_track_only_when_view_changes(self):
        """보이는 데로 걸어가면 안 따라가고, 따라가도 배우가 멈추기 전에 놓는다."""
        d = film("until-dawn")
        next(x for x in scene(d, "새벽")["steps"] if "move" in x)["track"] = True
        scene(d, "새벽")["cast"]["제자"] = "사제"
        self.assertNotIn("Player 7\", \"Zeratul (Dark Templar)\", \"Anywhere\", \"따라가는", judge(d)[1].triggers())
        act = judge(film("until-dawn"))[1]
        self.assertEqual(len(act.chases), 1)

    def test_briefing(self):
        d = film("first-day")
        d["briefing"]["lines"][0] = "구경하는 맵입니다. 4분쯤 걸립니다."
        self.refused(d, "지루합니다")
        self.assertNotIn("\\x0", judge(film("until-dawn"))[1].briefing())


class Words(unittest.TestCase):
    """사용자가 할 법한 말이 코드를 안 고치고 대본만으로 되는가."""

    def ok(self, d):
        bad, act, _len = judge(d)
        self.assertEqual(bad, "")
        return act

    def test_01_one_minute_trailer(self):                                  # "1분짜리 예고편으로"
        d = film("until-dawn", minutes=1)
        d["scenes"] = [scene(d, "떠나는 마을"), scene(d, "새벽")]
        d["map"]["props"] = [p for p in d["map"]["props"] if p.get("side") != "저그"]
        d["sides"] = d["sides"][:1]                                        # 싸움이 없으면 한 편이면 되고 구경꾼이 7명이 된다
        d["cast"] = {k: c for k, c in d["cast"].items() if c["side"] == "기사단"}
        self.assertLess(self.ok(d).now, 75)

    def test_02_ten_minutes(self):                                         # "10분짜리로 길게"
        d = film("first-day", minutes=10)
        more = copy.deepcopy(d["scenes"])
        for s in more:
            s["id"] += " 둘"
        d["scenes"] += more + [{**copy.deepcopy(s), "id": s["id"] + " 셋"} for s in d["scenes"][:4]]
        self.assertGreater(self.ok(d).now, 540)

    def test_03_start_button(self):                                        # "방장이 시작 버튼 누르게 해 줘"
        for n in NAMES:                                                    # 안 적으면 버튼 없이 바로 시작한다
            self.assertNotIn("Bring(", self.ok(film(n)).triggers())
        self.assertIn('"Protoss Zealot", "대기실/시작", At least, 1)', self.ok(hosted("until-dawn")).triggers())

    def test_04_no_kick(self):                                             # "시작 비콘은 두고 강퇴는 빼 줘"
        d = hosted("until-dawn")
        del d["start"]["seats"]
        text = self.ok(d).triggers()
        self.assertNotIn("Defeat()", text)
        self.assertIn("Command(", text)

    def test_05_my_music(self):                                            # "내 음악 파일 깔아 줘"
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "theme.wav")
            with wave.open(path, "wb") as f:
                f.setnchannels(1), f.setsampwidth(2), f.setframerate(22050), f.writeframes(b"\0\0" * 22050 * 2)
            d = film("first-day", own_sounds={"테마": path})
            scene(d, "출근")["steps"].insert(0, {"sound": "테마"})
            self.assertIn('Play WAV("staredit\\\\wav\\\\own1.wav", 2000)', self.ok(d).triggers())

    def test_06_dark(self):                                                # "밤처럼 어둡게"
        d = film("first-day")
        for s in d["scenes"]:
            s["light"] = "actors"
        self.assertNotIn('Create Unit("구경꾼", "Map Revealer"', self.ok(d).triggers())

    def test_07_betrayal(self):                                            # "중간에 배신하는 장면 넣어 줘"
        d = film("until-dawn")
        scene(d, "마지막 부탁")["steps"].append({"give": "제자", "side": "저그"})
        scene(d, "세 번째 싸움")["steps"] = [{"look": "서쪽입구"}, {"say": "제자", "text": "저는 이제 저쪽입니다."}, {"fight": {"at": "다리", "a": ["노장"], "b": ["울트라", "저글링"], "win": "all", "seconds": 9}}]
        self.assertIn('Give Units to Player("Player 7", "Player 8", "Zeratul (Dark Templar)"', self.ok(d).triggers())

    def test_08_other_ending(self):                                        # "마지막에 스승이 살아남게"
        d = film("until-dawn")
        for s in scene(d, "세 번째 싸움")["steps"]:
            s.pop("_", None)
        scene(d, "세 번째 싸움")["steps"] = [x for x in scene(d, "세 번째 싸움")["steps"] if x.get("kill") != "노장"]
        scene(d, "새벽")["cast"]["노장"] = "사제"
        self.ok(d)

    def test_09_narration_only(self):                                      # "대사 없이 해설로만"
        d = film("post-twelve")
        for s in d["scenes"]:
            for x in s["steps"]:
                if "say" in x:
                    del x["say"]
                    x.pop("off", None)
                    x["tell"] = x.pop("text", "해설입니다.") if "grow" not in x else "x"
        self.ok(d)

    def test_10_cut_to_speaker(self):                                      # "말하는 사람을 번갈아 비춰 줘"
        d = film("first-day")
        before = len(self.ok(d).cams)
        for s in d["scenes"]:
            s["follow"] = "cut"
            for x in s["steps"]:                                           # 얼굴을 번갈아 비추면 물건은 look 으로 따로 보여 준다
                x.pop("show", None)
        self.assertGreater(len(self.ok(d).cams), before + 10)


    def test_11_lights_on(self):                                           # "어둡다가 불이 탁 켜지게"
        d = film("post-twelve")
        scene(d, "안쪽 방")["steps"].insert(3, {"light": "stage"})
        self.assertIn('Create Unit("구경꾼", "Map Revealer", 1, "초소 불 1")', self.ok(d).triggers())


class Maps(unittest.TestCase):
    """예시를 실제로 만들고, 저장본의 트리거를 여러 인원으로 끝까지 돌린다."""

    def film(self, name, d=None):
        d = d or film(name)
        with tempfile.TemporaryDirectory() as tmp:
            groups, _look, act, cli = recipe.judge(d, me=os.path.join(HERE, "examples", name + ".json"), tmp=tmp)
            self.assertFalse([x for v in groups.values() for x in v])
            out = os.path.join(tmp, "done.scx")
            recipe.build(out, d, act, cli, tmp)
            saved, rng = recipe.scmap.Cli(out), random.Random(1)
            text, units, places = saved.trigger_text(), saved.units(), saved.run("location", "list", out)
            saved.trigger_text, saved.units, saved.run = lambda: text, lambda: units, lambda *a: places
            for _ in range(4):                                              # 아무 자리에나 몇 명이 앉고, 아무 때나 한 명이 나간다
                seats = sorted(rng.sample(act.people, rng.randint(1, len(act.people))))
                quitter, when = (rng.choice(seats), rng.randint(50, 5000)) if len(seats) > 1 else (None, 0)
                w = recipe.replay(saved, d, act, seats, lambda w: w.leave(quitter) if w.frame == when and quitter and quitter not in w.ended else None)
                self.assertEqual(recipe.faults_of(w, act, seats, quitter), [])
                end = [f for f, p, n in w.scenes if n == "끝"][0] - [f for f, p, n in w.scenes][0]
                want = act.rows[-1]["begin"] - act.rows[0]["begin"]
                self.assertAlmostEqual(end * script.FRAME, want, delta=.2)   # 몇 명이 보든 시간이 같다

    def test_first_day(self):
        self.film("first-day")

    def test_post_twelve(self):
        self.film("post-twelve")

    def test_start_button(self):
        self.film("until-dawn", hosted("until-dawn"))

    def test_until_dawn(self):
        self.film("until-dawn")


class Engine(unittest.TestCase):
    def test_wait(self):
        """Wait 3000 은 72프레임, Wait 1 은 1프레임."""
        self.assertEqual((script.frames(3000), script.frames(1), script.frames(42)), (72, 1, 2))
        text = 'Trigger("Player 1"){\nConditions:\n\tAlways();\n\nActions:\n\tComment("가");\n\tWait(3000);\n\tComment("나");\n\tWait(1);\n\tVictory();\n}'
        w = show.World(text, {}, ["Player 1"], [], "구경꾼", lambda u: 1).play(1000)
        self.assertEqual(w.scenes[1][0] - w.scenes[0][0], 72)
        self.assertEqual(w.ended, {"Player 1": "Victory"})

    def test_two_waits_collide(self):
        one = 'Trigger("Player 1"){\nConditions:\n\tAlways();\n\nActions:\n\tWait(2000);\n\tComment("x");\n}'
        self.assertGreater(show.World(one + "\n\n" + one, {}, ["Player 1"], [], "구경꾼", lambda u: 1).play(300).clash, 0)


if __name__ == "__main__":
    unittest.main()
