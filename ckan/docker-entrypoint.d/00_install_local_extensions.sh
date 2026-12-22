#!/bin/bash

# SPDX-FileCopyrightText: 2024 PNED G.I.E.
#
# SPDX-License-Identifier: AGPL-3.0-only

# Install the extensions of the src_extensions volume mount (the development stack mounts ./src there).
#
# Run as a script it returns non-zero when an install or the import check fails. The production image
# has no src_extensions, and its start script sources this file, so everything is a function that
# returns instead of exiting.

install_local_extensions() {
    local ext_dir="/srv/app/src_extensions"
    local pins="${APP_DIR}/requirements-pins.txt"
    local constraints="${APP_DIR}/requirements-constraints.txt"
    local ext module failed=0

    if ! compgen -G "${ext_dir}/ckanext-*" > /dev/null; then
        echo "[local-extensions] No extensions in ${ext_dir}, nothing to install"
        return 0
    fi
    echo "[local-extensions] Installing local extensions from ${ext_dir}"

    # The security pins constrain every install, so an extension cannot downgrade a pinned package.
    # The constraints are the pins without their hashes: requirements-constraints.txt, which CI checks
    # against the pins.
    if [ ! -s "$pins" ] || [ ! -s "$constraints" ]; then
        echo "[local-extensions] ERROR: cannot read the security pins (${pins}) or their constraints (${constraints})"
        return 1
    fi

    # uv installs the packages (the images put it in /opt/uv). An image from before uv has none.
    if ! command -v uv > /dev/null; then
        echo "[local-extensions] ERROR: uv is not installed: rebuild the image (bin/compose build ckan-dev)"
        return 1
    fi

    # The hashed install of the pins comes first, as in the Dockerfiles, so every later install is
    # constrained by them. The site_packages volume keeps the packages of its first run, so the pins of
    # the image never reach a volume that is older than them: only this install brings them there.
    echo "[local-extensions] Installing the security pins"
    uv pip install --only-binary :all: --require-hashes --no-deps -r "$pins" || failed=1

    for ext in "${ext_dir}"/ckanext-*; do
        [ -d "$ext" ] || continue
        echo "[local-extensions] Installing $ext"
        # An extension with a pyproject.toml carries its requirements there; an older one may still have a file.
        if [ -f "$ext/requirements.txt" ]; then
            echo "[local-extensions] Installing requirements from $ext/requirements.txt"
            uv pip install -c "$constraints" -r "$ext/requirements.txt" || failed=1
        fi
        uv pip install -c "$constraints" -e "$ext" || failed=1
    done

    # The extensions are installed editable, so a change in src/ is live without another install.
    # Say where each one is imported from: a copy left in site-packages by an older install would shadow it.
    for ext in "${ext_dir}"/ckanext-*; do
        [ -d "$ext" ] || continue
        # The module is what the extension holds under ckanext/, not a guess from the folder name: the folder
        # ckanext-userportal holds ckanext.gdi_userportal.
        for module_dir in "$ext"/ckanext/*/; do
            [ -f "${module_dir}__init__.py" ] || continue
            module="ckanext.$(basename "$module_dir")"
        if ! python3 -c 'import importlib, sys; path = list(importlib.import_module(sys.argv[1]).__path__)[0]; print("[local-extensions] " + sys.argv[1] + " is imported from " + path); sys.exit(0 if path.startswith(sys.argv[2]) else 1)' "$module" "$ext"; then
            echo "[local-extensions] ERROR: $module is not imported from $ext (or cannot be imported)"
            failed=1
        fi
        done
    done

    if [ "$failed" -ne 0 ]; then
        return 1
    fi
    echo "[local-extensions] Done installing local extensions"
}

install_local_extensions
