// A window that passes for the default browser. On SIGUSR1 it asks to be shown, the way
// a browser that is already running does: without saying which click caused it.
import Gtk from 'gi://Gtk?version=4.0';
import GLib from 'gi://GLib';
import GLibUnix from 'gi://GLibUnix';

GLib.set_prgname('c2s-browser');
Gtk.init();
const window = new Gtk.Window({title: 'Browser', default_width: 700, default_height: 500});
window.present();
GLibUnix.signal_add_full(GLib.PRIORITY_DEFAULT, 10, () => {
    window.present();
    return GLib.SOURCE_CONTINUE;
});
new GLib.MainLoop(null, false).run();
