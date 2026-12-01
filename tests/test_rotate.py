"""Rotate screen: arrow-to-rotation maths and touch calibration carried across a rotation,
checked against the same pygame rotation the framebuffer display uses."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
import pygame

from netmon.screens import rotate as R

PANEL = (480, 320)          # native framebuffer size of the 3.5" panel


def logical_size(rot):
    return PANEL if rot in (0, 180) else (PANEL[1], PANEL[0])


def find(surf, colour):
    w, h = surf.get_size()
    for y in range(h):
        for x in range(w):
            if surf.get_at((x, y))[:3] == colour:
                return x, y
    return None


def through_panel(rot_old, rot_new, point):
    """Draw a marker at `point` in the old logical frame, send it to the panel the way
    FBDisplay.show does, then read it back in the new logical frame."""
    surf = pygame.Surface(logical_size(rot_old))
    surf.fill((0, 0, 0))
    surf.set_at(point, (255, 0, 0))
    panel = pygame.transform.rotate(surf, rot_old)
    assert panel.get_size() == PANEL
    back = pygame.transform.rotate(panel, -rot_new)
    assert back.get_size() == logical_size(rot_new)
    return find(back, (255, 0, 0))


class RotateMaths(unittest.TestCase):
    def test_tapped_edge_becomes_the_top(self):
        for rot in (0, 90, 180, 270):
            W, H = logical_size(rot)
            mids = {"up": (W // 2, 0), "down": (W // 2, H - 1),
                    "left": (0, H // 2), "right": (W - 1, H // 2)}
            for edge, pt in mids.items():
                new = R.new_rotation(rot, edge)
                x, y = through_panel(rot, new, pt)
                self.assertEqual(y, 0, f"rotation {rot}, {edge} arrow -> {new}: marker at {(x, y)}")

    def test_calibration_follows_the_picture(self):
        identity = [1, 0, 0, 0, 1, 0]            # raw reading == old logical position
        for rot in (0, 90, 180, 270):
            W, H = logical_size(rot)
            for edge in R.EDGES:
                new = R.new_rotation(rot, edge)
                cal = R.rotate_calibration(identity, (W, H), new - rot)
                for pt in ((10, 20), (W - 30, 5), (7, H - 9), (W // 2, H // 2)):
                    got = through_panel(rot, new, pt)
                    a, b, c, d, e, f = cal
                    px, py = a * pt[0] + b * pt[1] + c, d * pt[0] + e * pt[1] + f
                    # continuous coordinates vs pixel indices differ by at most one pixel
                    self.assertLessEqual(abs(px - got[0]), 1, (rot, edge, pt, got, (px, py)))
                    self.assertLessEqual(abs(py - got[1]), 1, (rot, edge, pt, got, (px, py)))

    def test_no_calibration_stays_none(self):
        self.assertIsNone(R.rotate_calibration(None, (480, 320), 90))

    def test_orientation_label(self):
        self.assertEqual(R.orientation_label(90, (480, 320), 0), "Portrait")
        self.assertEqual(R.orientation_label(180, (480, 320), 0), "Landscape")
        self.assertEqual(R.orientation_label(270, (320, 480), 90), "Portrait")
        self.assertEqual(R.orientation_label(0, (320, 480), 90), "Landscape")


if __name__ == "__main__":
    unittest.main()
