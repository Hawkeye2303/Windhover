"""A stand-in for the game window, for testing the X11 side without Path of Exile 2.

    python tools/linux/stand_in_game.py [seconds] [item text file | picture]

Needs the python-xlib package (the app itself doesn't). A fullscreen window with the game's title and class. Prints every key it receives, and puts
the item text on the clipboard on Ctrl+Alt+C, as the game does. With a picture (.png) it shows
that at its top left and copies nothing, as with no item under the mouse."""
import sys
import time

from Xlib import X, XK, Xatom, display
from Xlib.protocol import event as ev

seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 60
shown = sys.argv[2] if len(sys.argv) > 2 else ""
picture = shown if shown.endswith(".png") else ""
item = open(shown, encoding="utf-8").read() if shown and not picture else "Item Class: Rings\n"
d = display.Display()
s = d.screen()
w = s.root.create_window(0, 0, s.width_in_pixels, s.height_in_pixels, 0, X.CopyFromParent,
                         background_pixel=0x203040,
                         event_mask=X.KeyPressMask | X.KeyReleaseMask | X.ButtonPressMask
                         | X.FocusChangeMask)
w.set_wm_class("steam_app_2694490", "steam_app_2694490")
w.set_wm_name("Path of Exile 2")
utf8, clip, targets = (d.intern_atom(n) for n in ("UTF8_STRING", "CLIPBOARD", "TARGETS"))
w.change_property(d.intern_atom("_NET_WM_NAME"), utf8, 8, b"Path of Exile 2")
w.change_property(d.intern_atom("_NET_WM_STATE"), Xatom.ATOM, 32,
                  [d.intern_atom("_NET_WM_STATE_FULLSCREEN")])
if picture:
    from PySide6.QtGui import QImage
    im = QImage(picture).convertToFormat(QImage.Format.Format_RGB32)
    pixmap = w.create_pixmap(s.width_in_pixels, s.height_in_pixels, s.root_depth)
    gc = pixmap.create_gc(foreground=0x203040)
    pixmap.fill_rectangle(gc, 0, 0, s.width_in_pixels, s.height_in_pixels)
    for y in range(0, im.height(), 16):   # one request holds only so much
        rows = im.copy(0, y, im.width(), min(16, im.height() - y))
        pixmap.put_image(gc, 0, y, rows.width(), rows.height(), X.ZPixmap, s.root_depth, 0,
                         bytes(rows.constBits()))
    w.change_attributes(background_pixmap=pixmap)
w.map()
d.flush()
end = time.time() + seconds
while time.time() < end:
    while d.pending_events():
        e = d.next_event()
        if e.type in (X.KeyPress, X.KeyRelease):
            key = XK.keysym_to_string(d.keycode_to_keysym(e.detail, 0)) or e.detail
            print("down" if e.type == X.KeyPress else "up", key, "state", e.state, flush=True)
            if e.type == X.KeyPress and key == "c" and e.state & 12 == 12 and not picture:
                w.set_selection_owner(clip, e.time)
                print("COPIED", flush=True)
        elif e.type == X.ButtonPress:
            print("click", e.root_x, e.root_y, flush=True)
        elif e.type == X.SelectionRequest:
            ok = e.target in (utf8, targets)
            if e.target == utf8:
                e.requestor.change_property(e.property, utf8, 8, item.encode())
            elif e.target == targets:
                e.requestor.change_property(e.property, Xatom.ATOM, 32, [utf8, targets])
            e.requestor.send_event(ev.SelectionNotify(
                time=e.time, requestor=e.requestor, selection=e.selection, target=e.target,
                property=e.property if ok else X.NONE))
        elif e.type in (X.FocusIn, X.FocusOut):
            print("focus", "in" if e.type == X.FocusIn else "out", "mode", e.mode, flush=True)
    d.flush()
    time.sleep(0.005)
