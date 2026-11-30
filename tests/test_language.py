"""Regression set of complete prompts, never used by the local classifier's fit."""

import unittest

from simtrail.language import COMPILER, _fit, compile_prompt


VISITS = [
    ("Visit the azure marker, then return to our base.", ["blue", "home"]),
    ("Move to the yellow waypoint and visit the cobalt station", ["amber", "blue"]),
    ("Travel to the amber checkpoint; go to the starting point.", ["amber", "home"]),
    ("Please go to our home base, then visit the ocean blue marker", ["home", "blue"]),
    ("First reach the gold waypoint, next approach the blue target", ["amber", "blue"]),
    ("Go home, then head to the charging dock", ["home", "home"]),
    ("go to cobalt and then go to gold, finally return home", ["blue", "amber", "home"]),
    ("走到蓝色路标，随后到琥珀站，最后回到原点。", ["blue", "amber", "home"]),
    ("前往黄色路标，再访问蓝色站点", ["amber", "blue"]),
    ("请到海蓝站点，接着回充电基地", ["blue", "home"]),
    ("先返回基地，去金色信标，最后回家！", ["home", "amber", "home"]),
    ("先去蓝站，再到黄站，然后回家", ["blue", "amber", "home"]),
    ("去黄站，再到黄站", ["amber", "amber"]),
    ("蓝色信标、原点", ["blue", "home"]),
    ("Visit the azure checkpoint，然后回充电站", ["blue", "home"]),
]
REJECT = [
    "go to the green station", "go to blue unless amber is blocked",
    "do not go to blue", "visit blue before going home", "blue or amber",
    "drive backwards to the blue station", "blue and unlock the door",
    "visit blue and then", "go to the station", "go to the blue amber station",
    "去绿色站点", "不要去蓝色站点", "如果没障碍就去黄站", "先去蓝站，然后跳舞",
    "也许去蓝站", "去蓝站或黄站", "一直去蓝站直到没电",
    "visit the amber station twice", "go to blue twice", "选择距离最近的蓝色站点",
    "home,blue,amber,home,blue,amber,home", "", "a" * 501,
]


class LanguageTest(unittest.TestCase):
    def test_held_out_routes(self):
        for prompt, expected in VISITS:
            with self.subTest(prompt=prompt):
                result = compile_prompt(prompt)
                self.assertEqual(result["goals"], expected)
                self.assertEqual(result["compiler"], COMPILER)
                self.assertEqual([s["goal"] for s in result["steps"]], expected)
                for step in result["steps"]:
                    self.assertTrue(step["example"])
                    self.assertGreaterEqual(step["margin"], 0.10)
                    self.assertLessEqual(step["score"], 1)

    def test_abstains_from_unsupported_and_ambiguous_prompts(self):
        for prompt in REJECT:
            with self.subTest(prompt=prompt), self.assertRaises(ValueError):
                compile_prompt(prompt)

    def test_explanations_are_reproducible(self):
        prompt = "Visit the blue beacon, then head to the amber target"
        expected = compile_prompt(prompt)
        _fit.cache_clear()
        self.assertEqual(compile_prompt(prompt), expected)


if __name__ == "__main__":
    unittest.main()
