// gjs -m tests/page.js: a colourful window for the tests to look at.
// gjs -m tests/page.js text: a sidebar, a table and a paragraph to read.
import Gdk from 'gi://Gdk?version=4.0';
import Gio from 'gi://Gio';
import Gtk from 'gi://Gtk?version=4.0';

const TEXT = ARGV[0] === 'text';
const label = (text, extra = {}) => new Gtk.Label({label: text, xalign: 0, yalign: 0, ...extra});

function textPage() {
    const box = new Gtk.Box();
    const side = new Gtk.Box({orientation: Gtk.Orientation.VERTICAL, spacing: 40, width_request: 300, css_classes: ['side']});
    for (const t of ['Inbox', 'Drafts and templates', 'Archive', 'Travel plans', 'Shared with me', 'Settings'])
        side.append(label(t));
    const main = new Gtk.Box({orientation: Gtk.Orientation.VERTICAL, spacing: 36, css_classes: ['main'], hexpand: true});
    const grid = new Gtk.Grid({row_spacing: 28, column_spacing: 70});
    [['Price', 'nine euros', 'free'], ['Works', 'only online', 'everywhere'], ['Speed', 'about a second', 'rather slow']].forEach((row, y) =>
        row.forEach((t, x) => grid.attach(label(t), x, y, 1, 1)));
    main.append(grid);
    main.append(label('The harbour was quiet that morning. Two boats came in with\nthe tide, and nobody hurried to meet them. By noon the fog\nhad lifted and the whole town was out in the sun.'));
    main.append(label('Questions? Write to hello@example.org or call +48 600 123 456.'));
    box.append(side);
    box.append(main);
    return box;
}

const app = new Gtk.Application({application_id: 'org.c2s.TestPage', flags: Gio.ApplicationFlags.NON_UNIQUE});
app.connect('activate', () => {
    const css = new Gtk.CssProvider();
    css.load_from_string(TEXT
        ? 'window { background: #1d1d20; color: #eee; font: 12pt "Adwaita Sans"; } .side { background: #2a2a2e; padding: 40px 24px; } .main { padding: 40px 60px; }'
        : 'window { background: linear-gradient(135deg, #e66100, #813d9c 45%, #1c71d8); }');
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, 600);
    new Gtk.ApplicationWindow({application: app, title: 'Field Notes', decorated: false, child: TEXT ? textPage() : null}).present();
});
app.run([]);
