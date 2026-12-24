// Client for the on-device helper that finds text, objects and QR codes.
// Speaks JSON Lines over a pipe; the protocol is described in c2s_helper.py.
//
// There is one helper per search: it starts when the screen is frozen and is
// gone as soon as the search closes, so nothing stays in memory in between.

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

const PYTHON = GLib.build_filenamev([GLib.get_user_data_dir(), 'circle-to-search', 'venv', 'bin', 'python']);

export const isInstalled = () => GLib.file_test(PYTHON, GLib.FileTest.IS_EXECUTABLE);

export class Vision {
    constructor(extensionPath) {
        this._nextId = 1;
        this._listeners = new Map();
        const launcher = new Gio.SubprocessLauncher({
            flags: Gio.SubprocessFlags.STDIN_PIPE | Gio.SubprocessFlags.STDOUT_PIPE |
                Gio.SubprocessFlags.STDERR_SILENCE |
                // Lets GLib start it without copying the whole shell process first.
                Gio.SubprocessFlags.INHERIT_FDS,
        });
        try {
            this._process = launcher.spawnv([PYTHON,
                GLib.build_filenamev([extensionPath, 'helper', 'c2s_helper.py'])]);
        } catch (e) {
            console.warn(`Circle to Search: could not start text recognition: ${e.message}`);
            return;
        }
        this._stdin = this._process.get_stdin_pipe();
        this._cancellable = new Gio.Cancellable();
        this._read(new Gio.DataInputStream({
            base_stream: this._process.get_stdout_pipe(),
            close_base_stream: true,
        }));
    }

    async _read(stream) {
        const decoder = new TextDecoder();
        try {
            for (;;) {
                const line = await new Promise((resolve, reject) => {
                    stream.read_line_async(GLib.PRIORITY_DEFAULT, this._cancellable, (s, res) => {
                        try {
                            resolve(s.read_line_finish(res)[0]);
                        } catch (e) {
                            reject(e);
                        }
                    });
                });
                if (line === null)
                    break;
                const message = JSON.parse(decoder.decode(line));
                this._listeners.get(message.id)?.(message);
            }
        } catch (e) {
            if (!e.matches?.(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
                console.warn(`Circle to Search: text recognition stopped: ${e.message}`);
        }
        this._process = null;
        for (const listener of this._listeners.values())
            listener({event: 'error', message: 'exited'});
        this._listeners.clear();
    }

    _send(message) {
        if (!this._process)
            return false;
        try {
            // Requests are far smaller than the pipe buffer, so this cannot block.
            this._stdin.write_all(`${JSON.stringify(message)}\n`, null);
            return true;
        } catch (e) {
            console.warn(`Circle to Search: ${e.message}`);
            return false;
        }
    }

    /** Look at a screenshot, in strips. Returns its number, or 0 if that isn't possible. */
    analyze(paths, listener) {
        const id = this._nextId++;
        this._listeners.set(id, listener);
        if (this._send({id, op: 'analyze', paths, delete: true}))
            return id;
        this._listeners.delete(id);
        return 0;
    }

    /** Read some of the lines that were found, before any asked for earlier. */
    read(id, lines) {
        return this._send({id, op: 'read', lines});
    }

    destroy() {
        this._listeners.clear();
        this._cancellable?.cancel();
        this._process?.force_exit();
        this._process = null;
    }
}
