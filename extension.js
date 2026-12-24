import Gio from 'gi://Gio';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension, gettext as _} from 'resource:///org/gnome/shell/extensions/extension.js';

import {Indicator} from './src/indicator.js';
import * as Launcher from './src/launcher.js';
import {Overlay} from './src/overlay.js';
import {ScreenshotButton} from './src/screenshotButton.js';
import {Vision, isInstalled} from './src/vision.js';

// Shortcut names are shared by the whole shell, so a plain "shortcut" would clash
// with other extensions, and only the first one would work.
const SHORTCUT = 'circle-to-search-shortcut';

export default class CircleToSearch extends Extension {
    enable() {
        this._settings = this.getSettings();
        this._icon = name => Gio.icon_new_for_string(`${this.path}/icons/${name}.svg`);

        Main.wm.addKeybinding(SHORTCUT, this._settings,
            Meta.KeyBindingFlags.IGNORE_AUTOREPEAT,
            Shell.ActionMode.NORMAL | Shell.ActionMode.OVERVIEW,
            () => this.start());

        this._settings.connectObject(
            'changed::show-screenshot-button', () => this._syncButtons(),
            'changed::show-indicator', () => this._syncButtons(), this);
        this._syncButtons();
    }

    disable() {
        Main.wm.removeKeybinding(SHORTCUT);
        this._settings.disconnectObject(this);
        this._overlay?.close(true);
        this._button?.destroy();
        this._button = null;
        this._indicator?.destroy();
        this._indicator = null;
        this._settings = null;
        this._icon = null;
        try {
            Launcher.cleanUp();
        } catch (e) {
            logError(e, 'Circle to Search');
        }
    }

    _syncButtons() {
        const sync = (current, key, create) => {
            if (this._settings.get_boolean(key))
                return current ?? create();
            current?.destroy();
            return null;
        };
        this._button = sync(this._button, 'show-screenshot-button', () => new ScreenshotButton(
            this._icon('io.github.CircleToSearch-symbolic'),
            picture => Launcher.attempt(async () => Launcher.searchImage((await picture).pixbuf))));
        this._indicator = sync(this._indicator, 'show-indicator', () => {
            const indicator = new Indicator(this._icon('io.github.CircleToSearch-symbolic'),
                () => this.start(), () => this.openPreferences());
            Main.panel.addToStatusArea(this.uuid, indicator);
            return indicator;
        });
    }

    /** Freeze the screen and open the overlay. */
    async start() {
        if (this._overlay || this._starting || Main.screenshotUI.visible)
            return;
        this._starting = true;
        // Load the models while the screen is being captured and the user aims.
        const vision = this._settings.get_boolean('recognize-text') && isInstalled() ? new Vision(this.path) : null;
        try {
            const [content, scale] = await new Shell.Screenshot().screenshot_stage_to_content();
            if (!this._settings) {
                vision?.destroy();
                return;
            }
            this._overlay = new Overlay({
                shot: {content, scale},
                settings: this._settings,
                icon: this._icon('io.github.CircleToSearch-symbolic'),
                vision,
            });
            this._overlay.connect('closed', () => (this._overlay = null));
            this._overlay.open();
        } catch (e) {
            vision?.destroy();
            logError(e, 'Circle to Search');
            Main.notifyError(_('Screen Capture Failed'), _('Try again in a moment'));
        } finally {
            this._starting = false;
        }
    }
}
