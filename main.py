"""Entry point for Yodeck Photo Prep."""

from __future__ import annotations

import ctypes
import sys

import customtkinter as ctk
from pillow_heif import register_heif_opener

from src.ui import YodeckPhotoPrepApp


def _enable_high_dpi() -> None:
    """Enable per-monitor DPI awareness on Windows for crisp text and icons."""
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def main() -> None:
    _enable_high_dpi()
    register_heif_opener()

    ctk.set_appearance_mode("system")
    ctk.set_default_color_theme("blue")

    app = YodeckPhotoPrepApp()
    app.mainloop()


if __name__ == "__main__":
    main()
