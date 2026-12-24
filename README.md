# DJ USB Builder

DJ USB Builder is a macOS desktop app for building a USB folder of WAV files and a portable playlist from Apple Music playlist exports and local DRM-free audio files you legally own.

The last time I want to discover a missing track is during a set. The preview flags missing tracks and close matches so I can check the version before copying anything. The app works with local files and skips tracks flagged as protected.

![A fictional campus playlist with a close match awaiting review and a missing track.](docs/preview.png)

_A fictional campus playlist with a close match awaiting review and a missing track._

## Why matching needs review

Two edits of a track can have identical tags. The matcher combines title (45%), artist (28%), album (10%), duration (7%) and combined text (10%). A score below 75 is a miss. Scores below 82 and candidates within three points of the winner need review. These are heuristic scores, not probabilities. The preview proposes the top source. Leave it unchecked if the version is wrong.

## Try it without a USB drive

After setup, run `python -m unittest discover -s tests -v`. The tests use invented metadata and temporary directories. They check playlist order, duplicate handling, report safety and blocked exports without playing or converting music. For the desktop workflow use an empty destination folder and your own files. Reports contain local paths and track names. Keep them private.

The app creates an M3U8 playlist, not a native Rekordbox device database. Verify the imported playlist on your own equipment. Conversion cannot recover detail lost to compression.

## Main Workflow

1. Plug in your USB drive.
2. Export a playlist from the macOS Music app:
   `File > Library > Export Playlist... > XML`.
3. Open DJ USB Builder.
4. Upload the XML, CSV, or TXT playlist.
5. Choose the USB drive.
6. Scan `~/Music`, `~/Downloads`, `~/Desktop`, external drives, and any custom folders.
7. Preview fuzzy matches with confidence scores.
8. Approve tied and low-confidence matches only when they are the exact version.
9. Click `Build WAV USB`.

After you manually download legal DRM-free files, click `Rescan After Downloads`. The app rescans Downloads, Music, Desktop, and the selected USB, then you can build again.

## What It Can Convert

Supported source files:

- `.wav`
- `.aiff`
- `.aif`
- `.flac`
- `.mp3`
- `.m4a`

Build behavior:

- Existing WAV files are copied directly.
- DRM-free AIFF, FLAC, MP3, and M4A files are converted to WAV with `ffmpeg`.
- Apple Music streaming downloads and FairPlay/DRM-protected files are skipped.
- Output files are named `Artist - Title.wav`.

## USB Output

```text
DJ_USB_Builder/
  WAV/
  Playlists/
    DJ_USB_Builder_Playlist.m3u8
  Missing Songs/
  Reports/
    Missing_Songs_Legal_Search.html
    Legal_Source_Search_Links.csv
    DJ_USB_Builder_Report.csv
    DJ_USB_Builder_Final_Summary.csv
    DJ_USB_Builder_Final_Summary.html
    Matched_Report.csv
    Missing_Report.csv
    DRM_Protected_Report.csv
    Duplicate_Report.csv
    Low_Confidence_Review_Report.csv
```

## Legal Sourcing Dashboard

For missing songs, the app creates a legal source dashboard and CSV with:

```text
Title, Artist, Best Source, Free/Paid, Format, URL, Notes
```

Legal sources include:

- SoundCloud official free downloads
- Bandcamp free/name-your-price
- Hypeddit
- The Artist Union
- Official artist websites
- Label free download pages
- Creative Commons libraries
- Beatport
- Traxsource
- Juno Download
- Qobuz
- 7digital
- iTunes / Apple
- Amazon Music

When reviewing results, prefer these formats in order of availability and price.

1. Free legal WAV
2. Free legal AIFF
3. Free legal FLAC
4. Free legal MP3/M4A
5. Paid legal WAV/AIFF
6. Paid legal MP3/M4A

Search links are starting points. Always verify the page is official or authorized, the version is correct, the file is DRM-free, and the license allows your intended use.

## Check Progress

The top dashboard shows:

- Total songs in the playlist
- Songs matched on your computer
- Songs copied to the USB
- Songs converted to WAV
- Songs already WAV
- Missing songs
- DRM-protected songs
- Duplicate matches
- Low-confidence matches

Export completion counts playlist entries, including repeated tracks. The scan only considers selected folders and skips file symlinks. An XML path cannot add a file outside those folders.

## Fix Missing Songs

Use the `One Click Fix Center`:

- `Review Low Confidence Matches`: jumps to the first match that needs manual review.
- `Open Missing Legal Search Dashboard`: opens a legal search dashboard for missing or blocked songs.
- `Rescan After Downloads`: rescans Downloads, Music, Desktop, external drives, and the selected USB.
- `Build / Rebuild WAV USB`: copies WAV files and converts legal DRM-free files to WAV.
- `Export Full Report`: writes the report package to `/DJ_USB_Builder/Reports/`.

When songs are missing, manually download legal DRM-free copies from official or authorized sources. Put those files in Downloads, Music, Desktop, or a custom folder, then click `Rescan After Downloads`.

## Confirm Rekordbox Readiness

Every build writes:

- `Reports/DJ_USB_Builder_Final_Summary.csv`
- `Reports/DJ_USB_Builder_Final_Summary.html`

The HTML summary includes:

- Completion bar
- Matched song count
- Missing song count
- DRM-protected song count
- Recommended next steps
- Rekordbox Readiness Check

The readiness check confirms:

- All USB audio files are WAV
- The `.m3u8` playlist exists
- Duplicate filenames were handled
- Missing songs are clearly reported
- The USB folder structure exists

## Setup on macOS

From Terminal:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Install `ffmpeg` with Homebrew:

```bash
brew install ffmpeg
```

If Homebrew is not installed, get it from [brew.sh](https://brew.sh/), then run `brew install ffmpeg`.

## Run

```bash
source .venv/bin/activate
python main.py
```

## Run From VS Code

1. Open the `dj_usb_builder` folder in VS Code.
2. Select the Python interpreter at `.venv/bin/python`.
3. Open `main.py`.
4. Click Run, or run `python main.py` from the VS Code terminal.

## Playlist Formats

### Apple Music XML

In the Music app:

1. Select your playlist.
2. Choose `File > Library > Export Playlist...`.
3. Save as XML.
4. Upload that XML file in DJ USB Builder.

### CSV

Common headers are supported, including `Title`, `Song`, `Name`, `Artist`, `Album`, `Duration`, `Time`, and `Length`.

### TXT

Each line can be:

```text
Artist - Title
Title by Artist
Title Only
```

## Notes

- The app preserves metadata where possible by copying WAV files with metadata and asking `ffmpeg` to map source metadata during conversion.
- Rekordbox compatibility can vary by player and USB filesystem. Format the USB appropriately before building if your decks require a specific format.
- Use the low-confidence review report to avoid accidentally copying the wrong remix, edit, mashup, or sample.
