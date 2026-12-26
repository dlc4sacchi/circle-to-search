import Adw from 'gi://Adw';
import Gdk from 'gi://Gdk';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Gtk from 'gi://Gtk';

import {ExtensionPreferences, gettext as _} from 'resource:///org/gnome/Shell/Extensions/js/extensions/prefs.js';

const DATA_DIR = GLib.build_filenamev([GLib.get_user_data_dir(), 'circle-to-search']);
const MODELS_DIR = GLib.build_filenamev([DATA_DIR, 'models']);
const PYTHON = GLib.build_filenamev([DATA_DIR, 'venv', 'bin', 'python']);

/** The languages text recognition can be taught, from the list setup.sh downloads from. */
function readLanguages(extensionPath) {
    const [, bytes] = GLib.file_get_contents(`${extensionPath}/helper/languages.json`);
    return JSON.parse(new TextDecoder().decode(bytes)).map(({id, title, subtitle, size, file, older}) => ({
        id, title, subtitle: subtitle ?? '', size,
        files: [file, older].filter(f => f).map(f => Gio.File.new_for_path(GLib.build_filenamev([MODELS_DIR, f]))),
    }));
}
const isAdded = language => language.files.some(file => file.query_exists(null));

/** Asks for a new shortcut. Calls `onChosen` with an accelerator, or '' to disable. */
const ShortcutDialog = GObject.registerClass(
class C2SShortcutDialog extends Adw.Dialog {
    _init(onChosen) {
        super._init({title: _('Set Shortcut'), content_width: 420, content_height: 260});
        const view = new Adw.ToolbarView();
        view.add_top_bar(new Adw.HeaderBar());
        view.set_content(new Adw.StatusPage({
            icon_name: 'preferences-desktop-keyboard-shortcuts-symbolic',
            title: _('Enter the New Shortcut'),
            description: _('Press Esc to cancel or Backspace to disable'),
            css_classes: ['compact'],
        }));
        this.set_child(view);

        const keys = new Gtk.EventControllerKey({propagation_phase: Gtk.PropagationPhase.CAPTURE});
        keys.connect('key-pressed', (_c, keyval, keycode, state) => {
            const mask = state & Gtk.accelerator_get_default_mod_mask() & ~Gdk.ModifierType.LOCK_MASK;
            if (!mask && keyval === Gdk.KEY_Escape) {
                this.close();
            } else if (!mask && keyval === Gdk.KEY_BackSpace) {
                onChosen('');
                this.close();
            } else if (mask && Gtk.accelerator_valid(keyval, mask)) {
                onChosen(Gtk.accelerator_name_with_keycode(null, keyval, keycode, mask));
                this.close();
            }
            return Gdk.EVENT_STOP;
        });
        this.add_controller(keys);
    }
});

export default class CircleToSearchPreferences extends ExtensionPreferences {
    fillPreferencesWindow(window) {
        const settings = this.getSettings();
        window.set_default_size(560, 640);
        window._settings = settings;

        const page = new Adw.PreferencesPage();
        window.add(page);

        const general = new Adw.PreferencesGroup();
        page.add(general);
        const shortcut = new Adw.ActionRow({
            title: _('Keyboard Shortcut'),
            subtitle: _('Start a search from anywhere'),
            activatable: true,
        });
        const label = new Adw.ShortcutLabel({disabled_text: _('Disabled'), valign: Gtk.Align.CENTER});
        const syncShortcut = () => label.set_accelerator(settings.get_strv('circle-to-search-shortcut')[0] ?? '');
        settings.connect('changed::circle-to-search-shortcut', syncShortcut);
        syncShortcut();
        shortcut.add_suffix(label);
        shortcut.connect('activated', () => new ShortcutDialog(
            accelerator => settings.set_strv('circle-to-search-shortcut', accelerator ? [accelerator] : [])).present(window));
        general.add(shortcut);
        general.add(this._switch(settings, 'show-indicator', _('Top Bar Button'),
            _('Click it to start a search')));
        general.add(this._switch(settings, 'show-screenshot-button', _('Screenshot Button'),
            _('Search the selected area, screen or window from the screenshot tool')));

        const search = new Adw.PreferencesGroup({
            title: _('Search'),
            description: _('Only the circled area or selected text is sent to Google, and only when you search'),
        });
        page.add(search);
        search.add(this._switch(settings, 'instant-search', _('Instant Search'),
            _('Search a moment after circling something, unless you adjust it first')));

        const text = new Adw.PreferencesGroup({title: _('Text Recognition')});
        page.add(text);
        this._addRecognition(text, settings, window);

        const help = new Adw.PreferencesGroup();
        page.add(help);
        const row = new Adw.ActionRow({title: _('Keyboard Shortcuts'), activatable: true});
        row.add_suffix(new Gtk.Image({icon_name: 'go-next-symbolic'}));
        row.connect('activated', () => this._shortcuts().present(window));
        help.add(row);
    }

    _switch(settings, key, title, subtitle) {
        const row = new Adw.SwitchRow({title, subtitle});
        settings.bind(key, row, 'active', Gio.SettingsBindFlags.DEFAULT);
        return row;
    }

    /** A switch once the helper is installed; before that, an Install button. */
    _addRecognition(group, settings, window) {
        const toggle = this._switch(settings, 'recognize-text', _('Text Recognition'),
            _('Find selectable text and objects on this device, without sending anything'));
        const install = new Adw.ActionRow({
            title: _('Text Recognition Not Installed'),
            subtitle: _('Needed to select text and snap to objects. Downloads about 200 MB.'),
        });
        const button = new Gtk.Button({label: _('Install'), valign: Gtk.Align.CENTER});
        const bar = new Gtk.ProgressBar({valign: Gtk.Align.CENTER, width_request: 120, visible: false});
        install.add_suffix(bar);
        install.add_suffix(button);
        group.add(toggle);
        group.add(install);
        const languageRow = this._languages(window);
        group.add(languageRow);

        const sync = () => {
            const installed = GLib.file_test(PYTHON, GLib.FileTest.IS_EXECUTABLE);
            toggle.visible = installed;
            install.visible = !installed;
            languageRow.visible = installed;
        };
        sync();
        button.connect('clicked', () => {
            button.visible = false;
            bar.visible = true;
            this._install([],
                (fraction, message) => {
                    bar.fraction = fraction;
                    install.subtitle = GLib.markup_escape_text(message, -1);
                },
                error => {
                    bar.visible = false;
                    button.visible = true;
                    if (error) {
                        install.title = _('Installation Failed');
                        install.subtitle = GLib.markup_escape_text(error, -1);
                        button.label = _('Try Again');
                    }
                    sync();
                    if (!error)
                        languageRow.activate();     // nothing can be read before one is added
                });
        });
    }

    /** A row that opens the page where languages are added and removed. */
    _languages(window) {
        const all = readLanguages(this.path);
        const row = new Adw.ActionRow({title: _('Languages'), activatable: true});
        row.add_suffix(new Gtk.Image({icon_name: 'go-next-symbolic'}));
        const sync = () => {
            const added = all.filter(isAdded).map(({title}) => title);
            row.subtitle = added.length ? added.join(', ') : _('Add a language to be able to select text');
        };
        sync();

        const list = new Adw.PreferencesGroup({
            description: _('Download the languages you want to select text in. The language of a text is detected automatically.'),
        });
        for (const language of all)
            list.add(this._language(language, sync));
        const page = new Adw.PreferencesPage();
        page.add(list);
        const view = new Adw.ToolbarView({content: page});
        view.add_top_bar(new Adw.HeaderBar());
        const subpage = new Adw.NavigationPage({title: _('Languages'), child: view});
        row.connect('activated', () => window.push_subpage(subpage));
        return row;
    }

    _language(language, onChanged) {
        const {id, title, subtitle, size, files} = language;
        const row = new Adw.ActionRow({title, subtitle});
        const bar = new Gtk.ProgressBar({valign: Gtk.Align.CENTER, width_request: 120, visible: false});
        const megabytes = new Gtk.Label({label: GLib.format_size(size), css_classes: ['dim-label', 'numeric']});
        const button = (icon_name, tooltip_text) =>
            new Gtk.Button({icon_name, tooltip_text, valign: Gtk.Align.CENTER, css_classes: ['flat']});
        const add = button('folder-download-symbolic', _('Download'));
        const remove = button('user-trash-symbolic', _('Remove'));
        for (const widget of [megabytes, bar, add, remove])
            row.add_suffix(widget);
        const sync = () => {
            const added = isAdded(language);
            bar.visible = false;
            megabytes.visible = add.visible = !added;
            remove.visible = added;
            onChanged();
        };
        sync();
        add.connect('clicked', () => {
            megabytes.visible = add.visible = false;
            bar.fraction = 0;
            bar.visible = true;
            row.subtitle = subtitle;
            this._install(['--add', id], fraction => (bar.fraction = fraction), error => {
                if (error)
                    row.subtitle = GLib.markup_escape_text(error, -1);
                sync();
            });
        });
        remove.connect('clicked', () => {
            row.subtitle = subtitle;
            try {
                files.filter(file => file.query_exists(null)).forEach(file => file.delete(null));
            } catch (e) {
                row.subtitle = GLib.markup_escape_text(e.message, -1);
            }
            sync();
        });
        return row;
    }

    _install(args, onProgress, onDone) {
        let process;
        try {
            process = Gio.Subprocess.new(['bash', `${this.path}/helper/setup.sh`, ...args],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE);
        } catch (e) {
            onDone(e.message);
            return;
        }
        const stream = new Gio.DataInputStream({base_stream: process.get_stdout_pipe()});
        let error = '';
        const next = () => stream.read_line_async(GLib.PRIORITY_DEFAULT, null, (s, res) => {
            const [line] = s.read_line_finish_utf8(res);
            if (line === null) {
                process.wait_async(null, () => onDone(
                    process.get_successful() ? '' : error || _('Check your internet connection and try again')));
                return;
            }
            const [, percent, message] = line.match(/^PROGRESS (\d+) (.*)/) ?? [];
            if (percent)
                onProgress(Number(percent) / 100, message);
            else if (line.startsWith('ERROR '))
                error = line.slice(6);
            next();
        });
        next();
    }

    _shortcuts() {
        const dialog = new Adw.ShortcutsDialog();
        const section = (title, items) => {
            const s = new Adw.ShortcutsSection({title});
            for (const [name, accelerator] of items)
                s.add(new Adw.ShortcutsItem({title: name, accelerator}));
            dialog.add(s);
        };
        section(_('Search'), [
            [_('Search'), 'Return'],
            [_('Close'), 'Escape'],
        ]);
        section(_('Area'), [
            [_('Select an Area or Resize It'), 'Left Right Up Down'],
            [_('Move the Area'), '<Alt>Left <Alt>Right <Alt>Up <Alt>Down'],
            [_('Copy Image'), '<Control>c'],
        ]);
        section(_('Text'), [
            [_('Select All Text'), '<Control>a'],
            [_('Extend the Selection'), '<Shift>Left <Shift>Right'],
            [_('Copy Text'), '<Control>c'],
        ]);
        return dialog;
    }
}
