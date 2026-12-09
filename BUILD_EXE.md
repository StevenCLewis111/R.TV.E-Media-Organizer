# Making the Organizer into an .exe (auto-py-to-exe)

Do this on your Windows PC, in the folder where you unzipped the new version (the one with `setup.bat`).
Use the Python that has the add-ons installed: that's the one `setup.bat` made (`.venv`), so the .exe gets guessit, FFmpeg and the rest inside it.

## 1. Once: install the builder into that Python

Open a Command Prompt in the Organizer folder and run:

    .venv\Scripts\python -m pip install auto-py-to-exe
    .venv\Scripts\python -m auto_py_to_exe

(`py -m auto_py_to_exe` also works if `py` is the Python you ran `setup.bat` with, but the `.venv` one is the safe choice.
If a plain `py` was used and the .exe starts but says an add-on is missing, build again with the `.venv` line above.)

A browser page opens. Fill it in like this:

| Where | What to set |
|---|---|
| **Script Location** | `main.py` in the Organizer folder |
| **Onefile** | **One Directory** (a folder with `R.TV.E Media Organizer.exe` in it; starts fast and keeps your settings beside it) |
| **Console Window** | **Window Based (hide the console)** |
| **Icon** | `ui\assets\organizer.ico` |
| **Additional Files** (Add Folder / Add Files) | add the folder `ui\assets` and set its destination to `ui\assets`; add the folder `ui\fonts` with destination `ui\fonts`; add the file `VERSION` with destination `.` |
| **Advanced → Name** | `R.TV.E Media Organizer` |
| **Advanced → Paths** (`--paths`) | the Organizer folder, plus its `core`, `ui` and `tools` folders (4 entries) |
| **Advanced → Hidden Imports** (`--hidden-import`) | `PIL._tkinter_finder` and `send2trash` |
| **Advanced → Collect All** (`--collect-all`) | `guessit`, `babelfish`, `rebulk`, `imageio_ffmpeg`, `mutagen` (one entry each) |

Then press **CONVERT .PY TO .EXE**. When it finishes, the program is in `output\R.TV.E Media Organizer\`.

## 2. First start

1. Copy your existing `config` and `logs` folders from the old Organizer folder into `output\R.TV.E Media Organizer\`
   (next to the .exe). That keeps your settings, the title list, what you were converting and your undo history.
   If you skip this, it starts fresh.
2. Start `R.TV.E Media Organizer.exe`. Your settings, logs and lists live next to the .exe from now on.
3. Pin or make a shortcut to the .exe yourself; the .exe doesn't make a desktop shortcut.

## Notes

- Each new version: unzip it, run the steps in 1 again (auto-py-to-exe remembers nothing, so use *Settings → Export config to JSON* once and import it next time).
- If the .exe doesn't open, look in `logs\crash.log` next to it.
- Same thing without the browser page (this is what auto-py-to-exe runs under the hood), from the Organizer folder:

      .venv\Scripts\python -m PyInstaller --noconfirm --onedir --windowed --name "R.TV.E Media Organizer" --icon ui\assets\organizer.ico --paths . --paths core --paths ui --paths tools --add-data "ui\assets;ui\assets" --add-data "ui\fonts;ui\fonts" --add-data "VERSION;." --collect-all guessit --collect-all babelfish --collect-all rebulk --collect-all imageio_ffmpeg --collect-all mutagen --hidden-import send2trash --hidden-import PIL._tkinter_finder main.py

## Or let GitHub build it

`.github/workflows/build-exe.yml` builds the same .exe on a Windows machine at GitHub. Put the Organizer files in a GitHub repository
(keep the `.github` folder), open the **Actions** tab, choose **Build the Windows .exe**, press **Run workflow**, and download
**R.TV.E-Media-Organizer-exe** from the finished run. It also runs the .exe's own `--check` first, so a broken build shows as a red mark.
