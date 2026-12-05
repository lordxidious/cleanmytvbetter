"""The window: one fixed size, the page inside exactly the designed size."""
import unittest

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


if __name__ == "__main__":
    unittest.main()
