"""Having a part printed by 3D3D: the words and the address of the page. Nothing is sent from here: the person
drops the files on that page and presses Send there."""
from __future__ import annotations

from urllib.parse import quote

PAGE = "https://3d3d.ca/quote?for=printing&detail="


def words(name: str, size, bodies: int = 1) -> str:
    """Phone stand, 80 x 60 x 45 mm (3.15 x 2.36 x 1.77 in)"""
    mm, inches = (" x ".join(f"{value:.{places}f}".rstrip("0").rstrip(".") for value in values)
                  for values, places in ((size, 1), ([value / 25.4 for value in size], 2)))
    return f"{name}, {f'{bodies} bodies, ' if bodies > 1 else ''}{mm} mm ({inches} in)"


def link(text: str, count: int = 1) -> str:
    return PAGE + quote(f"{text}, {count} {'piece' if count == 1 else 'pieces'}", safe="")
