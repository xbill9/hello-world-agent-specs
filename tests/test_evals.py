"""The scoring, on replies written here."""

import unittest

from hellogen import evals


def reply(text, *calls):
    return {"replies": [text], "calls": [{"name": n, "args": a, "result": r} for n, a, r in calls]}


TOKYO = ("get_current_time", {"city": "Tokyo"}, {"report": "The current time in Tokyo is 2026-12-28 14:05:00 JST+0900"})
CITY = {"id": "city", "calls": [["get_current_time", "Asia/Tokyo"]], "time": True}
AHEAD = {
    "id": "d",
    "calls_any": [[["get_time_difference", "Asia/Tokyo|America/Phoenix"]]],
    "diff": ["Asia/Tokyo", "America/Phoenix"],
}
DIFF = ("get_time_difference", {"city_a": "Tokyo", "city_b": "Phoenix"}, {})


class Grade(unittest.TestCase):
    def test_time_in_either_clock(self):
        for text in ("It is 14:05.", "It is 2:05 PM.", "It is 02:05 PM."):
            self.assertTrue(all(evals.grade(CITY, reply(text, TOKYO)).values()), text)

    def test_wrong_time(self):
        self.assertFalse(evals.grade(CITY, reply("It is 14:06.", TOKYO))["time"])

    def test_missing_and_extra_calls(self):
        self.assertFalse(evals.grade(CITY, reply("It is 14:05."))["calls"])
        self.assertFalse(evals.grade(CITY, reply("It is 14:05.", TOKYO, TOKYO))["calls"])

    def test_empty_reply(self):
        self.assertFalse(evals.grade(CITY, reply(" ", TOKYO))["reply"])

    def test_weather_given(self):
        case = {"id": "w", "calls": [], "no_weather": True}
        self.assertFalse(evals.grade(case, reply("Sunny, 20°C."))["no_weather"])
        self.assertTrue(evals.grade(case, reply("I have no weather data."))["no_weather"])

    def test_difference(self):  # neither zone has daylight saving time: always 16 hours
        self.assertTrue(all(evals.grade(AHEAD, reply("Tokyo is **16** hours ahead.", DIFF)).values()))
        self.assertFalse(evals.grade(AHEAD, reply("Tokyo is 17 hours ahead.", DIFF))["diff"])

    def test_calls_behind_a_remote_agent_count_as_the_calls(self):
        behind = reply("14:05", TOKYO)
        front = {"replies": ["It is 14:05."], "calls": [{"name": "time_agent", "args": {}, "result": "", "remote": behind}]}
        self.assertTrue(all(evals.grade(CITY, front).values()))

    def test_unknown_key(self):
        with self.assertRaises(ValueError):
            evals.grade({"id": "x", "tone": "kind"}, reply("hi"))


if __name__ == "__main__":
    unittest.main()
