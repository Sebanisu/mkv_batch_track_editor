# MKV Episode Splitter

A terminal-based Textual application for splitting multi-episode MKV files into separate video files based on their chapter markers.

This is useful for Blu-ray or other releases where multiple episodes are stored in a single large MKV with each episode represented as a chapter.

I used AI to help make this.

<img width="947" height="1028" alt="image" src="https://github.com/user-attachments/assets/d8aaf83b-4c45-4931-ae75-22f316b98d04" />


## Features

* Opens an MKV file through a Textual file picker or command-line argument.
* Remembers the previously opened MKV and automatically reopens it on the next launch.
* Reads chapter information using `mkvextract`.
* Generates a thumbnail for each chapter using `ffmpeg`.
* Displays chapter thumbnails in a scrollable terminal interface.
* Click a chapter thumbnail to select a split point.
* Selected split points are highlighted in red.
* Chapter 1 cannot be selected as a split point.
* Selects the most recently clicked chapter as the preview target.
* Opens the selected chapter timestamp in `mpv` for preview.
* Splits the video using `mkvmerge`.
* Output files are created alongside the original MKV.
* Output files use the original filename with a numbered suffix.
* Lists available audio and subtitle tracks from the MKV.
* Optionally changes the audio track used by the output files.
* Optionally changes the subtitle track used by the output files.
* Selected audio tracks are moved to the first audio position and made the default audio track.
* Other audio tracks have their default flag cleared when changing the audio track.
* Selected subtitle tracks are moved to the first subtitle position and made the default subtitle track.
* Other subtitle tracks have their default flag cleared when changing the subtitle track.
* Optionally marks the selected subtitle track as forced.
* Other subtitle tracks have their forced flag cleared when changing the subtitle track.
* MPV preview uses the selected audio and subtitle tracks.

For example:

```text
My Show.mkv
My Show-001.mkv
My Show-002.mkv
My Show-003.mkv
```

## Requirements

This application is intended for Linux and currently uses:

* Python 3
* Textual
* textual-image
* textual-fspicker
* MPV
* MKVToolNix

  * `mkvextract`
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
which mkvextract
which mkvmerge
which mpv
```

## Running

From the project directory:

```bash
python mkv_episode_splitter.py
```

If no previously opened MKV is available, the application will open a file picker.

You can also provide an MKV directly:

```bash
python mkv_episode_splitter.py "/path/to/video.mkv"
```

A command-line file takes priority over the previously opened file.

The last selected file is stored in:

```text
~/.config/mkv_episode_splitter/last_file.conf
```

## Using the Splitter

1. Open the application.
2. Select an MKV file if one is not already remembered.
3. The application reads the chapter markers.
4. Thumbnails are generated for the chapters.
5. Click the chapters where a new episode should begin.
6. Selected split points are highlighted in red.
7. Click a chapter to make it the current preview target.
8. Click **Preview** to open that chapter in MPV.
9. Click **Split MKV** to split the video.
10. The resulting MKV files are written to the same directory as the source file.

Chapter 1 is automatically ignored as a split point because it represents the beginning of the original video. It can still be used as the MPV preview target.

Multiple chapters can be selected as split points at the same time.

The most recently clicked chapter is used when **Preview** is pressed.

## Audio and Subtitle Tracks

The application can optionally modify the audio and subtitle tracks when
creating the split files.

### Audio

Enable **Change audio track** and select the desired audio track.

When enabled:

- The selected audio track is moved to the first audio position.
- The selected audio track is made the default audio track.
- Other audio tracks retain their original order relative to each other.
- Other audio tracks have their default flag cleared.

This allows the resulting files to automatically use the selected audio track
when opened in a media player.

### Subtitles

Enable **Change subtitle track** and select the desired subtitle track.

When enabled:

- The selected subtitle track is moved to the first subtitle position.
- The selected subtitle track is made the default subtitle track.
- Other subtitle tracks retain their original order relative to each other.
- Other subtitle tracks have their default flag cleared.

The **Force selected subtitle** option can additionally mark the selected
subtitle track as forced.

When enabled:

- The selected subtitle receives the forced-display flag.
- Other subtitle tracks have their forced-display flag cleared.

### Preview

The **Preview** button opens the selected chapter in MPV.

If audio or subtitle track changes are enabled, MPV uses the selected tracks
for the preview.

The forced-subtitle setting affects the resulting MKV file rather than
restricting MPV to displaying only already-forced subtitle events during
preview.

## Desktop Launcher

The application can be launched from the Linux application menu using a `.desktop` file.

For example:

```ini
[Desktop Entry]
Version=1.0
Type=Application
Name=MKV Episode Splitter
Comment=Split multi-episode MKV files into individual episodes
Exec=kitty -- python /home/sebanisu/dev/mkv_episode_splitter/mkv_episode_splitter.py
Path=/mnt/media/pool/Videos
Terminal=false
Categories=AudioVideo;Video;
Icon=video-x-generic
StartupNotify=true
```

The project is currently located at:

```text
~/dev/mkv_episode_splitter/
```

The application runs inside Kitty because the interface is a terminal-based Textual application.

## Project Structure

```text
mkv_episode_splitter/

├── LICENSE
├── README.md
└── mkv_episode_splitter.py
```

## How It Works

The application uses the MKV's chapter metadata to determine potential episode boundaries.

For each chapter:

1. `mkvextract` extracts the chapter timestamps.
2. `ffprobe` determines the total video duration.
3. The application calculates a midpoint between the current chapter and the next chapter.
4. For the final chapter, the midpoint is calculated using the end of the video.
5. `ffmpeg` extracts a single frame at that midpoint for use as a thumbnail.
6. The user selects the desired chapter boundaries.
7. The user can preview a chapter by opening its timestamp in MPV.
8. `mkvmerge` splits the original MKV at the selected chapter numbers.

The thumbnails are generated at a width of 640 pixels while preserving the source aspect ratio.

The original source file is not modified.

## License

This project is released into the public domain under the Unlicense. See the [LICENSE](LICENSE) file for full details.
