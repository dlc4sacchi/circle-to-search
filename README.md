<p align="center">
  <img src="icons/io.github.CircleToSearch.svg" width="96" alt="Circle to Search icon">
</p>

<h1 align="center">Circle to Search</h1>

<p align="center">
  Circle, tap, or select anything on your screen and search it with Google Lens.
  A GNOME Shell 51 extension.
</p>

<p align="center">
  <a href="https://github.com/dlc4sacchi/circle-to-search">Source</a>
  ·
  <a href="https://github.com/dlc4sacchi/circle-to-search/issues">Issues</a>
</p>

## Demo

<p align="center">
  <video controls poster="https://raw.githubusercontent.com/dlc4sacchi/circle-to-search/main/docs/media/circle-to-search-demo.png" width="960">
    <source src="https://raw.githubusercontent.com/dlc4sacchi/circle-to-search/main/docs/media/circle-to-search-demo.mp4" type="video/mp4">
    <a href="https://raw.githubusercontent.com/dlc4sacchi/circle-to-search/main/docs/media/circle-to-search-demo.mp4">Watch the demo video</a>
  </video>
</p>

If the video player is not available, [open the MP4 directly](https://raw.githubusercontent.com/dlc4sacchi/circle-to-search/main/docs/media/circle-to-search-demo.mp4).

## Features

- Start with **Super+Shift+C** or the button in the top bar.
- Circle or scribble over an object to search it.
- Click an image to search it without drawing.
- Drag across text to select it, then search, copy, translate, or open a link.
- Click a word, link, address, or number to select the complete item.
- Double-click or triple-click text to select a sentence or paragraph.
- Type a question about the selected area or the whole screen.
- Hold **Ctrl**, or use the secondary mouse button, to draw over text.
- Send a selected area from the GNOME screenshot tool with its round button.

## Install

```bash
make install
```

Log out and back in, then enable **Circle to Search** in the Extensions app. Open
its preferences and choose **Install** under **Text Recognition** if you want
selectable on-screen text. Circling and image search work without text recognition.

### Requirements

- GNOME Shell 51
- Python 3.12–3.15 for optional local text recognition
- `uv` or `pip` to install the pinned recognition dependencies
- A default browser that can open Google Lens

The first text-recognition setup downloads its dependencies into a private
virtual environment under `~/.local/share/circle-to-search/`.

## Privacy

Text, objects, and QR codes are detected on this computer. Nothing is sent until
you search. A search sends only the selected area or text to Google through your
own browser. Temporary screenshots are stored in a file readable only by you and
removed after 90 seconds.

## How it works

- `src/overlay.js` freezes the screen and handles gestures.
- `src/layers.js` draws the shade, stroke, selection, and action bar.
- `src/launcher.js` hands the selection to the default browser. Lens performs the
  upload in the browser session that opened it.
- `helper/` is a short-lived local process for text, object, and QR recognition.

## Development

```bash
make test                 # unit, end-to-end, and scaling tests
make pack                 # build a distributable extension archive
tools/nested.sh start     # start an isolated headless GNOME Shell
tools/drive.py 'return 1+1'
tools/video/make.sh       # record and edit the demo video
```

The nested shell has its own settings, session bus, and resource limits. It does
not change the current desktop session.

The design notes and visual explorations live in [`docs/design`](docs/design) and
[`docs/icon-explorations`](docs/icon-explorations).

## License

GPL-2.0-or-later. This project is not affiliated with Google.
