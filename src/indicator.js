// The button in the top bar.

import Atk from 'gi://Atk';
import Clutter from 'gi://Clutter';
import GObject from 'gi://GObject';
import St from 'gi://St';

import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import {gettext as _} from 'resource:///org/gnome/shell/extensions/extension.js';

export const Indicator = GObject.registerClass(
class C2SIndicator extends PanelMenu.Button {
    /** A click starts a search, a secondary click opens the settings. */
    _init(icon, onActivate, onSettings) {
        super._init(0.5, _('Circle to Search'), true);
        this.accessible_role = Atk.Role.BUTTON;
        this.add_child(new St.Icon({gicon: icon, style_class: 'system-status-icon'}));

        for (const [button, action] of [[Clutter.BUTTON_PRIMARY, onActivate], [Clutter.BUTTON_SECONDARY, onSettings]]) {
            const click = new Clutter.ClickGesture({required_button: button});
            click.connect('recognize', action);
            this.add_action(click);
        }
        const keys = new Clutter.KeyController();
        keys.connect('key-release', () => {
            const [, symbol] = keys.get_key();
            if (![Clutter.KEY_Return, Clutter.KEY_KP_Enter, Clutter.KEY_space].includes(symbol))
                return Clutter.EVENT_PROPAGATE;
            onActivate();
            return Clutter.EVENT_STOP;
        });
        this.add_action(keys);
    }
});
