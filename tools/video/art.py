#!/usr/bin/env python3
"""Draw everything in the video that isn't the recording: art.py OUT_DIR [--tall]
Words, key caps, pointers and the logo, as PNGs with an art.json that says where things go."""
import json, os, struct, sys
import cairo, gi
gi.require_version("Pango", "1.0"); gi.require_version("PangoCairo", "1.0"); gi.require_version("Rsvg", "2.0")
from gi.repository import Pango, PangoCairo, Rsvg

OUT = sys.argv[1]
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../..")
os.makedirs(OUT, exist_ok=True)
art = {}


def surface(w, h):
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, int(w), int(h))
    return s, cairo.Context(s)


def layout(cr, text, size, weight, spacing=0):
    l = PangoCairo.create_layout(cr)
    font = Pango.FontDescription("Adwaita Sans")
    font.set_absolute_size(size * Pango.SCALE)
    font.set_weight(weight)
    l.set_font_description(font)
    attrs = Pango.AttrList()
    attrs.insert(Pango.attr_letter_spacing_new(int(spacing * size * Pango.SCALE)))
    l.set_attributes(attrs)
    l.set_text(text, -1)
    return l


def words(name, text, size, weight=Pango.Weight.BOLD, spacing=-0.022, color=(1, 1, 1, 1), pad=12):
    """Each word on its own, so they can arrive one after the other."""
    _, probe = surface(8, 8)
    lines = text.split("\n")
    width = max(layout(probe, l, size, weight, spacing).get_pixel_size()[0] for l in lines)
    height, out = 0, []
    for line in lines:
        whole = layout(probe, line, size, weight, spacing)
        indent, at = (width - whole.get_pixel_size()[0]) / 2, 0
        for word in line.split(" "):
            i = len(out)
            x = indent + whole.index_to_pos(len(line[:at].encode())).x / Pango.SCALE
            word_image(name, i, word, size, weight, spacing, color, pad)
            out.append({"file": f"{name}-{i}.png", "x": x - pad, "y": height - pad})
            at += len(word) + 1
        height += int(size * 1.14)
    art[name] = {"width": width, "height": height, "words": out}


def word_image(name, i, word, size, weight, spacing, color, pad):
    _, probe = surface(8, 8)
    w, h = layout(probe, word, size, weight, spacing).get_pixel_size()
    s, cr = surface(w + 2 * pad, h + 2 * pad)
    cr.move_to(pad, pad)
    cr.set_source_rgba(*color)
    PangoCairo.show_layout(cr, layout(cr, word, size, weight, spacing))
    s.write_to_png(f"{OUT}/{name}-{i}.png")


def rounded(cr, x, y, w, h, r):
    cr.new_sub_path()
    for cx, cy, a in ((x + w - r, y + r, -1), (x + w - r, y + h - r, 0), (x + r, y + h - r, 1), (x + r, y + r, 2)):
        cr.arc(cx, cy, r, a * 1.5707963, (a + 1) * 1.5707963)
    cr.close_path()


def key(name, label, size=34, height=92):
    _, probe = surface(8, 8)
    l = layout(probe, label, size, Pango.Weight.SEMIBOLD, 0)
    tw, th = l.get_pixel_size()
    w = max(height, tw + 56)
    for down in (0, 1):
        s, cr = surface(w + 16, height + 24)
        top, face = 8 + 7 * down, height
        rounded(cr, 8, 8 + 9, w, face, 20)          # the side of the cap
        cr.set_source_rgba(.055, .055, .07, 1); cr.fill()
        rounded(cr, 8, top, w, face, 20)            # its face
        g = cairo.LinearGradient(0, top, 0, top + face)
        a, b = ((.30, .30, .34), (.21, .21, .245)) if not down else ((.21, .52, .894), (.13, .42, .80))
        g.add_color_stop_rgb(0, *a); g.add_color_stop_rgb(1, *b)
        cr.set_source(g); cr.fill()
        rounded(cr, 9, top + 1, w - 2, face - 2, 19)
        cr.set_source_rgba(1, 1, 1, .16 if not down else .30); cr.set_line_width(2); cr.stroke()
        cr.move_to(8 + (w - tw) / 2, top + (face - th) / 2)
        cr.set_source_rgba(1, 1, 1, 1)
        PangoCairo.show_layout(cr, layout(cr, label, size, Pango.Weight.SEMIBOLD, 0))
        s.write_to_png(f"{OUT}/key-{name}-{down}.png")
    art[f"key-{name}"] = {"width": w, "height": height}


def pointer(name, file):
    """The largest size in the cursor theme GNOME ships."""
    data = open(f"/usr/share/icons/Adwaita/cursors/{file}", "rb").read()
    _, _, _, n = struct.unpack_from("<4sIII", data)
    toc = [struct.unpack_from("<III", data, 16 + 12 * i) for i in range(n)]
    _, size, pos = max(t for t in toc if t[0] == 0xfffd0002)
    w, h, hx, hy = struct.unpack_from("<IIII", data, pos + 16)
    s = cairo.ImageSurface.create_for_data(bytearray(data[pos + 36:pos + 36 + w * h * 4]), cairo.FORMAT_ARGB32, w, h)
    s.write_to_png(f"{OUT}/pointer-{name}.png")
    art[f"pointer-{name}"] = {"size": size, "hot": [hx, hy]}


def svg(name, file, size):
    handle = Rsvg.Handle.new_from_file(file)
    s, cr = surface(size, size)
    box = Rsvg.Rectangle(); box.x = box.y = 0; box.width = box.height = size
    handle.render_document(cr, box)
    s.write_to_png(f"{OUT}/{name}.png")


TALL = "--tall" in sys.argv
T, NL = (112, "\n") if TALL else (78, " ")
words("1", f"See something?{NL}Circle it.", T)
words("2", f"Then ask{NL}about it.", T)
words("3", f"Select text in{NL}any picture.", T)
words("4", f"Or use the{NL}screenshot tool.", T)
words("name", "Circle to Search", int(T * 1.18), Pango.Weight.HEAVY, -0.026)
words("for", "for GNOME", int(T * .56), Pango.Weight.MEDIUM, -0.01, (1, 1, 1, .72))
words("small", "Text is read on your computer. Loading times shortened.", int(T * (.37 if not TALL else .335)), Pango.Weight.NORMAL, 0, (1, 1, 1, .66))
for k, label in {"Super": "Super", "Shift": "Shift", "C": "C", "Print": "Print Screen", "Enter": "Enter"}.items():
    key(k, label)
for k, f in {"0": "default", "9": "crosshair", "10": "text", "14": "move", "2": "pointer"}.items():
    pointer(k, f)
svg("logo", f"{ROOT}/icons/io.github.CircleToSearch.svg", 512)
json.dump(art, open(f"{OUT}/art.json", "w"), indent=1)
print(json.dumps({k: v for k, v in art.items() if k.startswith(("pointer", "1", "name"))})[:900])
