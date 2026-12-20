"""The window: one fixed size, the page inside exactly the designed size."""
import unittest

from hypothesis import given, settings, strategies as st

from app.cytb import window


class Fake:
    class Screen:
        width, height = 1920, 1080
    screens = [Screen()]


class Window(unittest.TestCase):
    def test_fixed_size(self):
        opts = window.window_options(Fake)
        self.assertIs(opts["resizable"], False)
        self.assertNotIn("min_size", opts)
        self.assertEqual((opts["width"], opts["height"]), window.SIZE)

    def test_correction(self):
        size = window.SIZE
        self.assertIsNone(window.correction(size, window.PAGE))
        self.assertEqual(window.correction(size, (962, 682)), (size[0] - 2, size[1] - 2))   # thinner fixed border
        self.assertIsNone(window.correction(size, None))
        self.assertIsNone(window.correction(size, (0, 0)))


class Fit(unittest.TestCase):
    def test_no_screen_gives_designed_size(self):
        for screen in (None, (), (0, 1080), (1920, 0), (-1, 1080), (1920, -1), (0, 0)):
            self.assertEqual(window.fit(screen), (window.SIZE, window.MIN_SIZE), screen)

    def test_big_screen_gives_designed_size(self):
        self.assertEqual(window.fit((1920, 1080)), (window.SIZE, window.SIZE))

    def test_exactly_enough_room(self):
        screen = (window.SIZE[0], window.SIZE[1] + window.TASKBAR)
        self.assertEqual(window.fit(screen), (window.SIZE, window.SIZE))

    def test_one_short_each_way(self):
        screen = (window.SIZE[0] - 1, window.SIZE[1] + window.TASKBAR - 1)
        small = (window.SIZE[0] - 1, window.SIZE[1] - 1)
        self.assertEqual(window.fit(screen), (small, small))

    def test_small_screen_leaves_taskbar_room(self):
        self.assertEqual(window.fit((800, 600)), ((800, 552), (800, 552)))

    def test_narrow_only(self):
        self.assertEqual(window.fit((900, 1080)), ((900, window.SIZE[1]), (900, window.SIZE[1])))

    def test_short_only(self):
        self.assertEqual(window.fit((1920, 700)), ((window.SIZE[0], 652), (window.SIZE[0], 652)))

    def test_tiny_screen_keeps_one_pixel(self):
        self.assertEqual(window.fit((1, 1)), ((1, 1), (1, 1)))
        self.assertEqual(window.fit((300, 48)), ((300, 1), (300, 1)))
        self.assertEqual(window.fit((300, 49)), ((300, 1), (300, 1)))
        self.assertEqual(window.fit((300, 50)), ((300, 2), (300, 2)))
        self.assertEqual(window.fit((300, 10)), ((300, 1), (300, 1)))

    def test_constants(self):
        self.assertEqual(window.SIZE, (976, 719))
        self.assertEqual(window.MIN_SIZE, window.SIZE)
        self.assertEqual(window.TASKBAR, 48)

    def test_fuzz_fits_on_screen(self):
        @settings(derandomize=True, deadline=None, max_examples=200)
        @given(st.integers(-50, 5000), st.integers(-50, 5000))
        def check(w, h):
            size, smallest = window.fit((w, h))
            if w <= 0 or h <= 0:
                self.assertEqual((size, smallest), (window.SIZE, window.MIN_SIZE))
                return
            self.assertEqual(size, (min(976, w), min(719, max(h - 48, 1))))
            self.assertEqual(smallest, size)
            self.assertGreaterEqual(min(size), 1)
        check()


class Screen:
    def __init__(self, w, h):
        self.width, self.height = w, h


class Options(unittest.TestCase):
    def webview(self, *screens):
        class W:
            pass
        W.screens = list(screens)
        return W

    def test_big_screen(self):
        s = Screen(1920, 1080)
        self.assertEqual(window.window_options(self.webview(s)),
                         {"width": 976, "height": 719, "resizable": False, "screen": s})

    def test_main_screen_is_the_first(self):
        a, b = Screen(800, 600), Screen(1920, 1080)
        opts = window.window_options(self.webview(a, b))
        self.assertIs(opts["screen"], a)
        self.assertEqual((opts["width"], opts["height"]), (800, 552))

    def test_sizes_given_as_text(self):
        opts = window.window_options(self.webview(Screen("800", "600")))
        self.assertEqual((opts["width"], opts["height"]), (800, 552))

    def test_no_screens_attribute(self):
        self.assertEqual(window.window_options(object()), {"width": 976, "height": 719, "resizable": False})

    def test_empty_screen_list(self):
        self.assertEqual(window.window_options(self.webview()), {"width": 976, "height": 719, "resizable": False})

    def test_bad_screen_size(self):
        opts = window.window_options(self.webview(Screen("wide", 600)))
        self.assertEqual(opts, {"width": 976, "height": 719, "resizable": False})


class Correction(unittest.TestCase):
    def test_right_size_is_none(self):
        self.assertIsNone(window.correction((1, 2), (960, 680)))
        self.assertIsNone(window.correction((1, 2), ("960", "680")))

    def test_each_side(self):
        self.assertEqual(window.correction((976, 719), (961, 680)), (975, 719))
        self.assertEqual(window.correction((976, 719), (960, 681)), (976, 718))
        self.assertEqual(window.correction((1000, 700), (950, 690)), (1010, 690))

    def test_text_sizes(self):
        self.assertEqual(window.correction((976, 719), ("962", "682")), (974, 717))

    def test_extra_items_ignored(self):
        self.assertEqual(window.correction((976, 719), (962, 682, 5)), (974, 717))

    def test_unreadable_is_none(self):
        for inner in (None, (), (5,), ("a", "b"), (None, 1), 7):
            self.assertIsNone(window.correction((976, 719), inner), inner)

    def test_zero_or_less_is_none(self):
        for inner in ((0, 680), (960, 0), (-1, 680), (960, -1)):
            self.assertIsNone(window.correction((976, 719), inner), inner)

    def test_one_pixel_page(self):
        self.assertEqual(window.correction((976, 719), (1, 1)), (976 + 959, 719 + 679))

    def test_fuzz_correction_lands_on_page(self):
        @settings(derandomize=True, deadline=None, max_examples=200)
        @given(st.integers(1, 4000), st.integers(1, 4000))
        def check(w, h):
            got = window.correction((2000, 2000), (w, h))
            if (w, h) == window.PAGE:
                self.assertIsNone(got)
            else:
                self.assertEqual(got, (2000 + 960 - w, 2000 + 680 - h))
        check()


if __name__ == "__main__":
    unittest.main()
