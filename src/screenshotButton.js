// Adds a button to the Shell's screenshot tool that searches what is selected
// there (an area, a screen or a window) with Google Lens right away.

import Clutter from 'gi://Clutter';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Tooltip} from 'resource:///org/gnome/shell/ui/screenshot.js';
import {gettext as _} from 'resource:///org/gnome/shell/extensions/extension.js';

import * as Launcher from './launcher.js';

export class ScreenshotButton {
    /** @param {Function} onSearch - called with a promise for the picture */
    constructor(icon, onSearch) {
        const ui = Main.screenshotUI;
        this._ui = ui;

        // The panel is only as narrow as it is because the Shell never works out
        // again that its contents could expand. Adding or removing a child makes
        // it do so, which would stretch the panel across the screen, so spell out
        // what the panel looks like anyway. This has to outlive the button.
        ui._panel.x_expand = false;

        // A small round companion to the shutter, which stays in the centre.
        this._button = new St.Button({
            style_class: 'screenshot-ui-show-pointer-button c2s-lens-button',
            child: new St.Icon({gicon: icon}),
            accessible_name: _('Search with Google Lens'),
        });
        this._place = new St.Bin({
            style_class: 'c2s-lens-place',
            child: this._button,
            x_align: Clutter.ActorAlign.CENTER,
            y_align: Clutter.ActorAlign.CENTER,
            x_expand: true,
        });
        ui._bottomRowContainer.insert_child_above(this._place, ui._captureButton);
        this._tooltip = new Tooltip(this._button, {
            text: _('Search with Google Lens'),
            style_class: 'screenshot-ui-tooltip',
            visible: false,
        });
        ui.add_child(this._tooltip);

        ui._castButton.connectObject('notify::checked', () => this._sync(), this);
        this._sync();
        this._button.connect('clicked', () => {
            const picture = this._capture();
            if (!picture)
                return;
            this._tooltip.close();
            ui.close();
            onSearch(picture);
        });
    }

    /** The same pixels the shutter would save, without the pointer. */
    _capture() {
        const ui = this._ui;
        if (ui._windowButton.checked) {
            const window = ui._windowSelectors.flatMap(s => s.windows()).find(w => w.checked);
            const content = window?.windowContent;
            return content ? Launcher.capture(content.get_texture(), [0, 0, -1, -1], window.bufferScale) : null;
        }
        const content = ui._stageScreenshot.get_content();
        return content ? Launcher.capture(content.get_texture(), ui._getSelectedGeometry(true), ui._scale) : null;
    }

    /** There is no picture to search while recording. */
    _sync() {
        this._button.reactive = !this._ui._castButton.checked;
    }

    destroy() {
        this._ui._castButton.disconnectObject(this);
        this._tooltip.destroy();
        this._place.destroy();
    }
}
