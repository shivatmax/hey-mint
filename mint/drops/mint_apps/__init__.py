# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The Mint apps that take these files: one tile each, for those that are installed and on. An app says what it takes in its app.json
("files", mint-apps/README.md), so a new app needs nothing here."""

from mint.drops.kit import Choice, Drop

MOST = 6                            # apps for one drag
SWITCH = "app:"                     # + the app's id: its own check box


def _short(name: str) -> str:
    return name.removeprefix("Mint ")


class MintApps(Drop):
    id, title, order = "mint_apps", "Mint apps", 15
    about = "Open the files in a Mint app that takes them."

    def switches(self):
        from mint.tools import mint_apps
        return [(SWITCH + app.id, _short(app.name), f"Open files in {app.name}.")
                for app in sorted(mint_apps.installed().values(), key=lambda app: app.name.lower()) if app.files]

    def choices(self, paths):
        from mint import drops
        from mint.tools import mint_apps
        found = []
        for app in mint_apps.installed().values():
            files = mint_apps.takes_files(app, paths)
            if files is not None and mint_apps.is_on(app.id) and drops.is_on(SWITCH + app.id) and not mint_apps.why_not(app):
                found.append(("any" in files.types, app.name.lower(), app, files))         # (the ones made for this kind first)
        found.sort(key=lambda one: one[:2])
        return [Choice(f"{app.id} {files.key}", files.title, files.symbol or app.symbol,
                       "#" + "".join(f"{round(part * 255):02x}" for part in app.tint), app=True) for _, _, app, files in found[:MOST]]

    def do(self, key, paths, point):
        import threading
        ident, _, what = key.partition(" ")

        def work():
            from mint.app import lite_client
            from mint.tools import mint_apps
            answer = lite_client.request("mint_app_files", 12.0, id=ident, do=what, files=paths)
            if not answer.get("ok"):
                from PyObjCTools import AppHelper

                from mint.ui import notch
                app = mint_apps.get(ident)
                name = app.name if app else "The app"
                AppHelper.callAfter(notch.notch.show_error, f"{name} didn't open", f"It keeps stopping. Settings ▸ Mint apps ▸ {name} has Start again."
                                    if answer.get("error") == "it keeps stopping" else "Your files are as they were. Try again in a moment.")
        threading.Thread(target=work, daemon=True, name="notch-app-files").start()


DROP = MintApps()
