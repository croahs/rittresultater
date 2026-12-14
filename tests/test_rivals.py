import unittest

import rivals


def row(age_class="", cls=""):
    r = [""] * 10
    r[3], r[8] = cls, age_class
    return r


class TestClassSex(unittest.TestCase):
    def test_men_words(self):
        for text in ("Menn", "Elite Menn", "Senior menn", "Junior menn", "Aktiv menn U-23",
                     "Aktiv menn 30-39", "Herrer", "Herre Elite", "Herreklasse", "Mann 40",
                     "Menn50-59  Turløypa 54km", "ME"):
            self.assertEqual(rivals.class_sex(row(text)), "M", text)

    def test_women_words(self):
        for text in ("Kvinner", "Elite Kvinner", "Damer", "Dame elite", "K 40-44", "Jenter"):
            self.assertEqual(rivals.class_sex(row(text)), "K", text)

    def test_women_never_men(self):
        for text in ("Kvinner", "Damer", "Elite Kvinner", "Mannskap Kvinner"):
            self.assertNotEqual(rivals.class_sex(row(text)), "M", text)

    def test_mixed_class_is_unclear(self):
        self.assertIsNone(rivals.class_sex(row("Menn/Kvinner")))
        self.assertIsNone(rivals.class_sex(row("Kvinner og menn")))

    def test_neither(self):
        for text in ("", "Racer", "MTB/åpen", "Temposykkel"):
            self.assertIsNone(rivals.class_sex(row(text)), text)

    def test_age_class_wins_over_start_group(self):
        self.assertEqual(rivals.class_sex(row("K 40-44", "Menn")), "K")


if __name__ == "__main__":
    unittest.main()
