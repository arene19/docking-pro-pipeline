# Start here — Arene Docking Academic

One page, from the zip you downloaded to a result you can put in a slide. You need
Docker Desktop and about fifteen minutes, most of it waiting once.

## Windows — two steps

1. **Install Docker Desktop** and start it. Wait until its whale icon stops animating.
2. **Unzip this pack** somewhere short, such as `C:\AreneDocking`, and **double-click
   `open.bat`**.

The first start takes about a minute: it loads a 1.2 GB image out of the pack, starts the
app, waits for it to answer, and opens your browser at `http://127.0.0.1:8000/app`. Later
starts take a few seconds. A console window stays open while the app runs — closing it or
pressing Ctrl+C stops the app.

Windows marks every file in a zip downloaded from the internet. If it asks whether you
are sure you want to run `open.bat`, that is the mark, not a virus warning.

## The first screen asks for a key

Paste the value of `DOCKING_PRO_API_KEY` from the `.env` file in this folder. Tick
**Remember this device** first if you want this browser to keep the key until you log out.
Left unticked, the app asks for the key again after you close the browser tab or window.

It is your install's own key, generated when the pack was built. Keep it to yourself and
do not put it in an email.

Then accept the licence and privacy agreement. The **Privacy** tab has to be opened before
the accept button works.

## "No license key is installed" is not an error

Academic packs ship without a licence key, so the app says so plainly and runs as the
Academic edition. That line is expected. It is not a failed install.

## Your first result, in five steps

The app opens on a guided first run with a demo already loaded: human VKORC1, the target
of warfarin, with two compounds.

| Step | What you do |
|---|---|
| 1 | **Load the demo project** — already done for you |
| 2 | **Find the binding area.** Press the button. The demo structure was solved with a molecule bound in it, so the app uses that molecule's position rather than guessing a pocket |
| 3 | **Check the compounds** — the demo ships two |
| 4 | **Dock.** Vina, 4 exhaustiveness, 5 poses. Press **Dock now** |
| 5 | **Read the hit table and export it** |

Docking the two demo compounds takes well under a minute. A real screen of a few hundred
compounds takes hours — start with the demo so you know what a finished run looks like.

You get a ranked table on screen, a **CSV** with 32 columns per pose, and a **PDF** report.
The CSV begins with comment lines recording the version, the settings and the limits of
what the numbers mean; keep them with the data if you share it.

## Read the scores as a ranking, not a measurement

A docking score is a rough, fast estimate. It ranks compounds against each other on one
target far better than it predicts whether any one of them binds. `docs/SCIENTIFIC_LIMITATIONS.md`
is short and worth the five minutes before you put a number in a talk.

## Your proteins, ligands and results stay on this PC

Everything lives in this folder, under `workspaces/`. Nothing is uploaded, and the app
needs no internet after the first start. Back the folder up as you would any other data.

## Later patches

A bugfix arrives as a new pack. Unzip it and run **`update-from-pack.bat`** from it. That
keeps your `.env`, your projects and your results, and replaces only the program. Do not
copy a new pack's `.env` over yours — it holds your key.

## If it does not start

Docker Desktop not running is the common cause: start it and double-click `open.bat`
again. Otherwise `launch.log` in this folder records what happened on the last start, and
`CUSTOMER_INSTALL.md` under **Support** says how to send a diagnostic bundle.

## More detail

`CUSTOMER_INSTALL.md` in this folder covers Linux and Mac, upgrades, settings and the
rest.
