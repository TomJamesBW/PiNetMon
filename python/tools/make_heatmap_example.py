"""Write an example Wi-Fi survey, a simple floor plan and heatmap.html for the docs.

    python3 python/tools/make_heatmap_example.py docs/heatmap-example

Signals come from a simple path-loss model with walls; nothing is measured.
"""
import math
import os
import random
import sys
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from netmon.tools import heatmap as HM  # noqa: E402

WIDTH_M, DEPTH_M = 24.0, 16.0
ROWS, COLS = 4, 6
APS = [  # (bssid, ssid, channel, freq, band, x m, y m, tx dBm)
    ("10:00:00:00:00:01", "OfficeNet", 36, 5180, "5 GHz", 4.5, 4.0, -38),
    ("10:00:00:00:00:02", "OfficeNet", 44, 5220, "5 GHz", 19.0, 11.5, -38),
    ("10:00:00:00:00:11", "OfficeNet", 1, 2412, "2.4 GHz", 4.5, 4.0, -34),
    ("10:00:00:00:00:12", "OfficeNet", 11, 2462, "2.4 GHz", 19.0, 11.5, -34),
    ("10:00:00:00:00:21", "OfficeNet-Guest", 6, 2437, "2.4 GHz", 12.0, 2.0, -29),
    ("20:00:00:00:00:31", "DIRECT-Printer", 6, 2437, "2.4 GHz", 22.5, 2.0, -40),
]
WALLS = [((10, 0), (10, 7)), ((10, 9.5), (10, 16)), ((0, 8), (7, 8)), ((14, 8), (24, 8))]


def crossings(a, b):
    def ccw(p, q, r):
        return (r[1] - p[1]) * (q[0] - p[0]) > (q[1] - p[1]) * (r[0] - p[0])
    return sum(1 for c, d in WALLS if ccw(a, c, d) != ccw(b, c, d) and ccw(a, b, c) != ccw(a, b, d))


def signal(ap, x, y, rng):
    d = max(1.0, math.hypot(ap[5] - x, ap[6] - y))
    loss = 10 * 3.3 * math.log10(d) + 8 * crossings((ap[5], ap[6]), (x, y))
    return ap[7] - loss + rng.gauss(0, 1.5)


def build_survey(grid=True, seed=7):
    rng = random.Random(seed)
    name = "Example office, first floor" + ("" if grid else " (numbered points)")
    survey = HM.new_survey(name, "Field Kit 01", "wlan0", samples=3,
                           grid=(ROWS, COLS) if grid else None, order="snake")
    survey["id"] = "0" * 31 + ("1" if grid else "2")
    survey["created_at"] = survey["updated_at"] = "2026-11-30T10:00:00Z" if grid else "2026-11-30T09:00:00Z"
    for i, cell in enumerate(HM.walk_cells(ROWS, COLS, "snake")):
        x = (cell[1] + .5) * WIDTH_M / COLS
        y = (cell[0] + .5) * DEPTH_M / ROWS
        scans = []
        for _ in range(3):
            bss = []
            for ap in APS:
                s = signal(ap, x, y, rng)
                if s > -92:
                    bss.append(dict(bssid=ap[0], ssid=ap[1], freq=ap[3], channel=ap[2], band=ap[4],
                                    security="WPA2/WPA3" if ap[1] == "OfficeNet" else "WPA2",
                                    std="Wi-Fi 6" if ap[1].startswith("Office") else "Wi-Fi 4",
                                    width=80 if ap[4] == "5 GHz" else 20, signal=round(s)))
            scans.append(bss)
        point = dict(at=f"2026-11-30T10:{i:02d}:30Z", scans=3, connected=None,
                     readings=HM.aggregate(scans))
        best = max((r for r in point["readings"] if r["ssid"] == "OfficeNet"), key=lambda r: r["signal"])
        point["connected"] = dict(bssid=best["bssid"], ssid="OfficeNet", signal=round(best["signal"]),
                                  freq=best["freq"], tx_rate="866.7 MBit/s")
        HM.add_point(survey, point, cell if grid else None)
        survey["points"][-1]["at"] = point["at"]
    survey["updated_at"] = "2026-11-30T10:30:00Z"
    return survey


def floor_plan(path, px_per_m=40):
    import pygame
    w, h = int(WIDTH_M * px_per_m), int(DEPTH_M * px_per_m)
    s = pygame.Surface((w, h))
    s.fill((250, 250, 247))
    ink = (70, 78, 90)
    for (x0, y0), (x1, y1) in WALLS:
        pygame.draw.line(s, ink, (x0 * px_per_m, y0 * px_per_m), (x1 * px_per_m, y1 * px_per_m), 6)
    pygame.draw.rect(s, ink, (0, 0, w, h), 8)
    pygame.font.init()
    f = pygame.font.Font(None, 30)
    for label, x, y in (("Open office", 3, 3.5), ("Meeting", 15.5, 3.5), ("Kitchen", 2.5, 12),
                        ("Reception", 15.5, 12)):
        s.blit(f.render(label, True, (140, 146, 156)), (x * px_per_m, y * px_per_m))
    pygame.image.save(s, str(path))


def main(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for grid in (True, False):
        HM.save_survey(out, build_survey(grid))
    floor_plan(out / "example-floor-plan.png")
    print("wrote", out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ROOT.parent / "docs" / "heatmap-example")
