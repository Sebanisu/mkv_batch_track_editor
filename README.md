# MKV Batch Track Editor

A terminal-based Textual application for applying the same audio and subtitle track configuration to multiple MKV files.

This is useful for Blu-ray or other releases where a group of MKV files has the same track layout and you want to change the default audio or subtitle track across all of them without manually editing each file.

I used AI to help make this.

## Features

* Opens an MKV file through a Textual file picker or command-line argument.
* Uses the selected MKV's containing folder as the batch directory.
* Loads all MKV files in the folder.
* Remembers the previously opened folder and automatically reopens it on the next launch.
* Reads audio and subtitle tracks using `mkvmerge`.
* Checks the files for a consistent audio and subtitle track layout.
* Generates a thumbnail for each MKV using `ffmpeg`.
* Displays all video thumbnails in a scrollable terminal interface.
* Preserves the video's aspect ratio when displaying thumbnails.
* Hovering over a thumbnail displays a larger version of the image.
* Selects a video thumbnail as the preview target.
* Opens the selected video in `mpv` for preview.
* Optionally changes the audio track used by all output files.
* Optionally changes the subtitle track used by all output files.
* Selected audio tracks are moved to the first audio position and made the default audio track.
* Other audio tracks have their default flag cleared when changing the audio track.
* Selected subtitle tracks are moved to the first subtitle position and made the default subtitle track.
* Other subtitle tracks have their default flag cleared when changing the subtitle track.
* Optionally marks the selected subtitle track as forced.
* Other subtitle tracks have their forced flag cleared when changing the subtitle track.
* MPV preview uses the selected audio and subtitle tracks.
* Processes the MKV files one at a time.
* Uses temporary output files so an original file is only replaced after `mkvmerge` completes successfully.

## Requirements

This application is intended for Linux and currently uses:

* Python 3
* Textual
* textual-image
* textual-fspicker
* MPV
* MKVToolNix

  * `mkvmerge`
* FFmpeg

  * `ffmpeg`
  * `ffprobe`

### Arch Linux

The required packages can be installed with:

```bash
sudo pacman -S python ffmpeg mkvtoolnix mpv
```

The Python Textual packages can be installed through the Arch User Repository:

```bash
paru -S python-textual python-textual-image python-textual-fspicker
```

Verify that the required commands are available:

```bash
which ffmpeg
which ffprobe
which mkvmerge
which mpv
```

## Running

From the project directory:

```bash
python mkv_batch_track_editor.py
```

If no previously opened folder is available, the application will open a file picker. Select an MKV from the folder you want to process.

You can also provide either an MKV or folder directly:

```bash
python mkv_batch_track_editor.py "/path/to/video.mkv"
```

or:

```bash
python mkv_batch_track_editor.py "/path/to/videos"
```

When an MKV is supplied, its containing directory is used as the batch directory.

A command-line path takes priority over the previously opened folder.

The last selected folder is stored in:

```text
~/.config/mkv_batch_track_editor/last_folder.conf
```

## Using the Batch Track Editor

1. Open the application.
2. Select an MKV from the folder you want to process, or provide the folder on the command line.
3. The application finds all `.mkv` files in that folder.
4. The first MKV is used to determine the available audio and subtitle tracks.
5. The other MKVs are checked to make sure they have the same track layout.
6. Thumbnails are generated for the videos.
7. Enable **Change audio track** and/or **Change subtitle track**.
8. Select the desired track.
9. Click a video thumbnail if you want to preview one of the files.
10. Click **Preview** to open it in MPV.
11. Click **Apply Changes** to process all MKVs.

The application assumes the files being processed have the same track layout. This is important because the selected track IDs are applied to every file.

The original files are replaced only after the corresponding `mkvmerge` operation succeeds.

## Audio and Subtitle Tracks

The application can optionally modify the audio and subtitle tracks across all files in the batch.

### Audio

Enable **Change audio track** and select the desired audio track.

When enabled:

* The selected audio track is moved to the first audio position.
* The selected audio track is made the default audio track.
* Other audio tracks retain their original order relative to each other.
* Other audio tracks have their default flag cleared.

This allows all resulting files to automatically use the selected audio track when opened in a media player.

### Subtitles

Enable **Change subtitle track** and select the desired subtitle track.

When enabled:

* The selected subtitle track is moved to the first subtitle position.
* The selected subtitle track is made the default subtitle track.
* Other subtitle tracks retain their original order relative to each other.
* Other subtitle tracks have their default flag cleared.

The **Force selected subtitle** option can additionally mark the selected subtitle track as forced.

When enabled:

* The selected subtitle receives the forced-display flag.
* Other subtitle tracks have their forced-display flag cleared.

### Preview

The **Preview** button opens the selected video in MPV.

If audio or subtitle track changes are enabled, MPV uses the selected tracks for the preview.

The forced-subtitle setting is applied when creating the MKV rather than restricting MPV to displaying only already-forced subtitle events during preview.

## Thumbnails

A thumbnail is generated for each MKV using `ffmpeg`.

The thumbnail is generated from near the end of the video and scaled to a width of 640 pixels while preserving the source video's aspect ratio.

The thumbnail displayed in the terminal uses the video's actual width and height to maintain the correct aspect ratio.

Hovering over a thumbnail displays the larger generated image.

## Desktop Launcher

The application can be launched from the Linux application menu using a `.desktop` file.

For example:

```ini
[Desktop Entry]
Version=1.0
Type=Application
Name=MKV Batch Track Editor
Comment=Batch edit audio and subtitle tracks in MKV files
Exec=kitty -- python /home/sebanisu/dev/mkv_batch_track_editor/mkv_batch_track_editor.py
Path=/mnt/media/pool/Videos
Terminal=false
Categories=AudioVideo;Video;
Icon=video-x-generic
StartupNotify=true
```

The project is currently located at:

```text
~/dev/mkv_batch_track_editor/
```

The application runs inside Kitty because the interface is a terminal-based Textual application.

## How It Works

The application uses `mkvmerge -J` to inspect the first MKV and determine its audio and subtitle tracks.

For each MKV:

1. `ffprobe` determines the video dimensions.
2. `mkvmerge` reads the track information.
3. The track layout is compared against the first MKV.
4. `ffmpeg` generates a thumbnail for the video.
5. The user selects the desired audio and/or subtitle configuration.
6. `mpv` can preview a selected video using the chosen tracks.
7. `mkvmerge` remuxes each MKV using the selected track configuration.
8. The successfully processed temporary file replaces the original.

The application does **not** split the videos or modify chapter boundaries.

## Project Structure

```text
mkv_batch_track_editor/
├── LICENSE
├── README.md
└── mkv_batch_track_editor.py
```

## License

This project is released into the public domain under the Unlicense. See the [LICENSE](LICENSE) file for full details.
