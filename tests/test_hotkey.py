import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hotkey import parse_hotkey, normalize_hotkey

ALT, CTRL, SHIFT, WIN, NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000


class ParseHotkeyTest(unittest.TestCase):
    def test_bare_function_key(self):
        self.assertEqual(parse_hotkey("F8"), (NOREPEAT, 0x77))

    def test_modifiers_are_case_insensitive(self):
        self.assertEqual(parse_hotkey("alt+f10"), (ALT | NOREPEAT, 0x79))

    def test_multiple_modifiers_and_letter(self):
        self.assertEqual(parse_hotkey("Ctrl+Shift+K"), (CTRL | SHIFT | NOREPEAT, 0x4B))

    def test_win_modifier_and_digit(self):
        self.assertEqual(parse_hotkey("Win+3"), (WIN | NOREPEAT, 0x33))

    def test_numpad_and_nav_keys(self):
        self.assertEqual(parse_hotkey("Num5"), (NOREPEAT, 0x65))
        self.assertEqual(parse_hotkey("Shift+PageUp"), (SHIFT | NOREPEAT, 0x21))

    def test_bare_letter_is_rejected_because_it_would_eat_typing(self):
        with self.assertRaises(ValueError):
            parse_hotkey("K")
        with self.assertRaises(ValueError):
            parse_hotkey("Shift+K")      # still just a capital letter while typing

    def test_bare_digit_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_hotkey("7")

    def test_unknown_key_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_hotkey("Ctrl+Bogus")

    def test_modifier_only_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_hotkey("Ctrl+Alt")
        with self.assertRaises(ValueError):
            parse_hotkey("")

    def test_normalize_gives_canonical_spelling(self):
        self.assertEqual(normalize_hotkey(" shift + alt +f9 "), "Alt+Shift+F9")
        self.assertEqual(normalize_hotkey("control+pageup"), "Ctrl+PageUp")


if __name__ == "__main__":
    unittest.main()
