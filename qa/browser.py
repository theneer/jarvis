#!/usr/bin/env python3
"""A tiny, real WebKitGTK browser for the isolated Jarvis QA session.

This exists because the Snap Firefox cannot join a throwaway X11/DBus session on
this machine. It is a real WebKit renderer with real DOM, form controls, focus,
and keyboard input — not a screenshot or a mock form.
"""

from __future__ import annotations

import argparse
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gtk, WebKit2  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("--width", type=int, default=1180)
    parser.add_argument("--height", type=int, default=630)
    args = parser.parse_args()

    win = Gtk.Window(title="Northstar application — QA browser")
    win.set_wmclass("jarvis-qa-browser", "JarvisQaBrowser")
    win.set_default_size(args.width, args.height)
    win.set_position(Gtk.WindowPosition.CENTER)
    win.set_border_width(0)

    view = WebKit2.WebView()
    settings = view.get_settings()
    settings.set_enable_developer_extras(False)
    settings.set_enable_page_cache(False)
    view.load_uri(args.url)

    def on_load(_view, event):
        if event == WebKit2.LoadEvent.FINISHED:
            title = _view.get_title() or ""
            print(f"browser ready: {title}", flush=True)

    view.connect("load-changed", on_load)
    win.add(view)
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    win.present()
    print("browser window shown", flush=True)
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
