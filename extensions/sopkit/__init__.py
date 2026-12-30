"""Use the repository's workflow sources without installing into the vendor package."""

from pathlib import Path

__path__.append(str(Path(__file__).resolve().parents[2] / "qwenpaw" / "sop_center"))
