# Design: the one place to change how Arene Docking looks

| To change | Edit |
|---|---|
| Colours (background, text, accent, warnings, errors, ...) | `design/tokens.json` → `color` |
| Fonts and base text size | `design/tokens.json` → `font` |
| Corner rounding | `design/tokens.json` → `radius` |
| App icon (desktop apps, installers, browser tab) | drawn by `design/make-icon.py` in the token colours, so it follows colour changes; to use your own artwork, delete `"icon-generator"` from `tokens.json` and replace `design/icon.png` (square PNG, 1024×1024) |

Then apply it everywhere on this computer:

```powershell
.\apply-ui-everywhere.bat            # main folder, Docker app, no-Docker app, desktop apps
.\apply-ui-everywhere.bat -Packs     # ...and the release packs (slow; publishes nothing)
```

The script ends by checking every copy (the desktop exes, the no-Docker
install, Desktop and Start menu shortcut icons, the Docker images, the WSL
app and the packs) and fails, naming what is stale, if any still has the old
UI. Run that check alone with `scripts\check-ui-everywhere.ps1`.

## What reads the tokens

`scripts/apply-design.py` turns `tokens.json` into:

- `web/src/tokens.css`: the web app (served by Docker, the no-Docker app and the desktop app)
- `desktop/ui/tokens.css`: the desktop app's splash, settings and quit pages
- `src/docking_pro/export/design_tokens.py`: PDF report colours
- `desktop/src-tauri/icons/*` and `web/public/favicon.png`: icons, from `design/icon.png`

The generated files are committed, so a clean clone builds without running the
script. `tests/test_design_tokens.py` fails if they are out of date, or if a
hard-coded colour creeps back into `web/src/styles.css` or the desktop pages.

Layout and wording changes are made in the code as usual (`web/src/...`);
`apply-ui-everywhere.bat` rebuilds and installs those too.

Not driven by the tokens: the colour coding of interaction types in pose and
interaction diagrams (`web/src/interactionStyle.ts`), which is scientific
convention rather than theme, and the old Streamlit fallback UI.
