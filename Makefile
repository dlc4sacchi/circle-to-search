UUID := $(shell python3 -c 'import json; print(json.load(open("metadata.json"))["uuid"])')
FILES := metadata.json extension.js prefs.js stylesheet.css LICENSE src icons/*.svg helper/*.py helper/languages.json helper/setup.sh helper/requirements.txt schemas/*.xml

.PHONY: pack install uninstall test
pack:
	rm -rf build && mkdir -p build/$(UUID)
	cp -r --parents $(FILES) build/$(UUID)
	glib-compile-schemas --strict build/$(UUID)/schemas
	cd build/$(UUID) && zip -qr ../$(UUID).shell-extension.zip .

# A new extension shows up after logging out and back in (Wayland).
install: pack
	gnome-extensions install --force build/$(UUID).shell-extension.zip

uninstall:
	bash helper/setup.sh --remove
	gnome-extensions uninstall $(UUID)

test:
	tests/run.sh
