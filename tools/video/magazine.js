// gjs -m magazine.js PHOTO: a design magazine to circle things in.
import Adw from 'gi://Adw?version=1';
import Gdk from 'gi://Gdk?version=4.0';
import Gio from 'gi://Gio';
import Gtk from 'gi://Gtk?version=4.0';

const label = (text, css, extra = {}) => new Gtk.Label({label: text, xalign: 0, wrap: true, css_classes: [css], ...extra});
const app = new Adw.Application({application_id: 'org.example.Magazine', flags: Gio.ApplicationFlags.NON_UNIQUE});
app.connect('activate', () => {
    Adw.StyleManager.get_default().color_scheme = Adw.ColorScheme.FORCE_LIGHT;
    const css = new Gtk.CssProvider();
    css.load_from_string(`
        window { background: #fbf9f6; color: #26211c; }
        headerbar { background: #fbf9f6; box-shadow: none; }
        .kicker { font-size: 10.5pt; font-weight: 600; color: #b4531a; }
        .headline { font-family: "Noto Serif", serif; font-size: 35pt; font-weight: 500; letter-spacing: -0.8px; }
        .lead { font-size: 13.5pt; color: #6a6058; }
        .body { font-family: "Noto Serif", serif; font-size: 12pt; line-height: 1.55; }
        .photo { border-radius: 12px; }`);
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, 700);
    const page = new Gtk.Box({orientation: Gtk.Orientation.VERTICAL, spacing: 14, margin_start: 72, margin_end: 72, margin_top: 10, margin_bottom: 40});
    const title = new Gtk.Box({spacing: 48});
    title.append(label('A corner that\ncatches the light', 'headline', {hexpand: true}));
    title.append(label('One lamp, one chair and a plant that got out of hand. Three things are enough for a room you never want to leave.', 'lead', {max_width_chars: 36, width_chars: 36, valign: Gtk.Align.END, margin_bottom: 10}));
    page.append(title);
    const photo = new Gtk.Picture({file: Gio.File.new_for_path(ARGV[0]), content_fit: Gtk.ContentFit.COVER, css_classes: ['photo'], overflow: Gtk.Overflow.HIDDEN, height_request: 640, margin_top: 8});
    page.append(photo);
    const columns = new Gtk.Box({spacing: 40, homogeneous: true, margin_top: 12});
    for (const t of ['The sideboard came first. It was too long for the wall it was bought for, so it moved here, under the window.', 'Everything else followed the sun. By four in the afternoon it reaches the chair, and nobody gets up again.'])
        columns.append(label(t, 'body'));
    page.append(columns);
    const view = new Adw.ToolbarView({content: new Gtk.ScrolledWindow({child: page, hscrollbar_policy: Gtk.PolicyType.NEVER, vscrollbar_policy: Gtk.PolicyType.EXTERNAL})});
    view.add_top_bar(new Adw.HeaderBar({title_widget: new Adw.WindowTitle({title: 'Slow Rooms'})}));
    new Adw.ApplicationWindow({application: app, title: 'Slow Rooms', content: view, default_width: 1320, default_height: 920}).present();
});
app.run([]);
