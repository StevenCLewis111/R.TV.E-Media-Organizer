# R.TV.E Media Organizer

Gets your videos and music ready for the [Retro TV Emulator](https://github.com/StevenCLewis111/RetroTVEmulator): proper
names, the folder layout it expects, and converting what it can't play.

The Organize page is the whole program: open a folder, switch on the steps you want, and press Start.

- **Rename**: clean names (`Show S01E05`, `Movie (Year)`), captions and extras renamed with their video.
- **Convert**: everything that isn't mp4 becomes mp4 (up to the size you pick), several at once on every graphics
  card and the processor when the computer can handle it.
- **Sort**: shows into `Show\Show Season 1`, movies into folders, series, genres, ratings.
- **Clean up**: pictures, captions, metadata and text files go to your delete folder; whatever you don't pick comes along.

Every file shows with its resolution, length, size and type, and a **Changes** column with the new name and place.
Double-click to change anything; type one new name in a series and it offers to fill in the rest. No AI is used:
names come from the files, TVmaze, Wikipedia/Wikidata, TMDB (with your key) and an offline IMDb title list.

Setup: run `setup.bat` once (Python 3.12 from python.org). Start it with the desktop
shortcut or `run.bat`.
