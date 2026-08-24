#!/usr/bin/env python3

"""
MKV Splitter - Textual version

Select chapter boundaries from an MKV file and split the video with mkvmerge.

Requirements:
    - Python 3.12+
    - textual
    - textual-image
    - textual-fspicker
    - ffmpeg
    - ffprobe
    - mkvextract
    - mkvmerge

Usage:
    python mkv_splitter.py /path/to/video.mkv

If no video is supplied on the command line, a Textual file picker
will be displayed.
"""

import asyncio
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

from textual import work
from textual.app import App, ComposeResult
from textual.containers import Vertical, VerticalScroll, Grid, Container
from textual.widgets import (
    Button,
    Checkbox,
    Footer,
    Header,
    Label,
    Select,
    Static,
)

from textual_image.widget import AutoImage
from textual_image.renderable import Image
from textual.message import Message
from textual_fspicker import FileOpen

CONFIG_DIR = Path.home() / ".config" / "mkv_episode_splitter"
LAST_FILE = CONFIG_DIR / "last_file.conf"
# create directory if it doesn't exist
CONFIG_DIR.mkdir(parents=True, exist_ok=True)

class ChapterSelected(Message):
    """Sent when the user clicks a chapter thumbnail."""

    def __init__(self, chap_num: int) -> None:
        super().__init__()
        self.chap_num = chap_num

class TrackInfo:
    """
    Information about an MKV audio or subtitle track.
    """

    def __init__(
        self,
        track_id: int,
        track_type: str,
        language: str,
        name: str,
        codec: str,
        mpv_track_id: int,
    ) -> None:
        self.track_id = track_id
        self.track_type = track_type
        self.language = language
        self.name = name
        self.codec = codec

        # MPV numbers audio/subtitle tracks independently starting at 1.
        self.mpv_track_id = mpv_track_id

    def display_name(self) -> str:
        """
        Create the text shown in the track selector.
        """

        parts = []

        if self.language:
            parts.append(self.language)

        if self.name:
            parts.append(self.name)

        if self.codec:
            parts.append(self.codec)

        if not parts:
            return f"Track {self.track_id}"

        return " - ".join(parts)

    def __str__(self) -> str:
        return self.display_name()

# ---------------------------------------------------------------------------
# Chapter thumbnail widget
# ---------------------------------------------------------------------------
THUMBNAIL_HEIGHT = 4

class ChapterThumbnail(Static):
    """
    Displays a single chapter thumbnail.

    Clicking the widget toggles whether mkvmerge should split
    immediately before this chapter.
    """

    DEFAULT_CSS = """
    ChapterThumbnail {
        layout: vertical;
        width: auto;
        height: auto;
        min-height: 12;
        border: solid $primary 40%;
        padding: 1;
        margin: 1;
        background: $surface;
        align: center middle;
    }

    ChapterThumbnail:hover {
        border: solid $accent;
        background: $boost;
    }

    ChapterThumbnail.selected {
        border: solid $error;
        background: $error 20%;
    }

    ChapterThumbnail.disabled {
        border: solid $panel;
        color: $text-muted;
        background: $surface 50%;
    }

    ChapterThumbnail .thumbnail {
        width: 100%;
        height: 4;
        content-align: center middle;
    }

    ChapterThumbnail .chapter-label {
        width: 100%;
        height: auto;
        min-height: 3;             /* gives the text room so it isn’t cropped */
        content-align: center middle;
        text-align: center;
        padding: 0 1;
        text-wrap: wrap;           /* allow wrapping if timestamp is long */
    }
    """

    def __init__(
        self,
        chap_num: int,
        timestamp: str,
        image_path: Path,
        video_width: int,
        video_height: int,
    ) -> None:
        super().__init__()

        self.chap_num = chap_num
        self.timestamp = timestamp
        self.image_path = image_path

        if self.image_path.exists():
            self.tooltip = Image(self.image_path)
            
        self.thumbnail_height = THUMBNAIL_HEIGHT
        self.thumbnail_width = int(
            self.thumbnail_height * video_width / video_height
        )*3

        self.selected = False

    def compose(self) -> ComposeResult:
        if self.image_path.exists():
            yield AutoImage(
                self.image_path,
                classes="thumbnail",
            )
        else:
            yield Static(
                "No Thumbnail",
                classes="thumbnail",
            )

        yield Label(
            f"{self.chap_num}) {self.timestamp}",
            classes="chapter-label",
        )

    def on_mount(self) -> None:
        self.styles.width = self.thumbnail_width
        if self.chap_num == 1:
            self.add_class("disabled")

    def on_click(self) -> None:
        # Every chapter can be the preview target.
        self.post_message(
            ChapterSelected(self.chap_num)
        )

        # Chapter 1 cannot be selected as a split point.
        if self.chap_num == 1:
            return

        self.selected = not self.selected
        self.set_class(
            self.selected,
            "selected",
        )

# ---------------------------------------------------------------------------
# Main application
# ---------------------------------------------------------------------------

class MKVSplitterApp(App[None]):
    """
    Main Textual application.
    """

    TITLE = "MKV Splitter"

    CSS = """
    Screen {
        layout: vertical;
    }

    #instructions {
        height: auto;
        padding: 1 2;
        border: solid $panel;
        margin: 1;
    }

    #video-name {
        width: 100%;
        height: auto;
        min-height: 1;
        padding: 0 2 1 2;
        color: $text-muted;
        text-wrap: wrap;
    }

    #chapters {
        height: 1fr;
        width: 100%;
        border: solid $panel;
        margin: 0 1;
        overflow-y: auto;
    }

    #chapter-grid {
        width: 100%;
        height: auto;

        grid-size: 4;
        grid-gutter: 1;

        padding: 1;

        align: center top;
    }

    #bottom-bar {
        height: 4;
        dock: bottom;
        layout: horizontal;
        align: center middle;
        padding: 0 2;
        border-top: solid $panel;
    }

    #status {
        width: 1fr;
        height: 1;
        content-align: left middle;
    }

    #split-button {
        width: 20;
    }

    #preview-button {
        width: 15;
        margin-right: 1;
    }

    #select-file-button {
        width: 20;
        margin-right: 1;
    }

    Button {
        min-width: 15;
    }
    /* Make tooltips a bit wider and allow wrapping */
    Tooltip {
        max-width: 80;
    }
 
    #track-controls {
        height: auto;
        width: 100%;
        layout: horizontal;
        padding: 0 2;
        margin: 0 1 1 1;
        border: solid $panel;
    }

    #audio-controls {
        width: 1fr;
        height: auto;
        padding: 1;
    }

    #subtitle-controls {
        width: 1fr;
        height: auto;
        padding: 1;
    }

    #audio-select {
        width: 100%;
        margin-top: 1;
    }

    #subtitle-select {
        width: 100%;
        margin-top: 1;
    }

    #force-subtitles {
        margin-top: 1;
    }
    """

    BINDINGS = [
        ("q", "quit", "Quit"),
        ("s", "split", "Split"),
        ("p", "preview", "Preview"),
        ("o", "open_file", "Open MKV"),
        ("f", "open_folder", "Open Folder"),
    ]

    def __init__(self, video_path: str | Path | None = None) -> None:
        super().__init__()

        # The video path may come from the command line or the file picker.
        self.video_path: Path | None = (
            Path(video_path).resolve()
            if video_path
            else None
        )

        # Temporary working directory.
        self.temp_dir: Path | None = None

        # Generated files.
        self.thumb_dir: Path | None = None
        self.chapter_file: Path | None = None

        # Parsed chapters.
        self.chapters: list[tuple[int, str]] = []

        # Video duration in seconds.
        self.video_duration: float = 0.0

        # Prevent multiple split operations.
        self.is_splitting = False

        self.preview_chapter_num: int | None = None

        # -----------------------------------------------------------------------
        # Track selection
        # -----------------------------------------------------------------------
        self.all_tracks: list[int] = []

        # All audio tracks found in the MKV.
        self.audio_tracks: list[TrackInfo] = []

        # All subtitle tracks found in the MKV.
        self.subtitle_tracks: list[TrackInfo] = []

        # Track selected for audio replacement.
        self.selected_audio_track: TrackInfo | None = None

        # Track selected for subtitle replacement.
        self.selected_subtitle_track: TrackInfo | None = None

        # Whether the user wants to change the audio track.
        self.change_audio = False

        # Whether the user wants to change the subtitle track.
        self.change_subtitles = False

        # Whether the selected subtitle should be forced.
        self.force_subtitles = False

        self.video_width: int = 0
        self.video_height: int = 0

    def calculate_crc32(self, path: Path) -> str:
        """
        Calculate the CRC32 of a file.

        Returns the CRC32 as an eight-character uppercase hexadecimal string.
        """

        crc = 0

        with path.open("rb") as file:
            while chunk := file.read(1024 * 1024):
                crc = zlib.crc32(chunk, crc)

        return f"{crc & 0xFFFFFFFF:08X}"

    def rename_split_files(
            self,
            output_files: list[Path],
        ) -> list[Path]:
            """
            Rename split files so the CRC32 hash matches the new file.

            The source filename is expected to have an existing CRC32 at
            the end of the filename, for example:

                My Show_t00 [D6E74213].mkv

            Split files are renamed to:

                My Show_t00-001 [NEWCRC32].mkv
                My Show_t00-002 [NEWCRC32].mkv
                My Show_t00-003 [NEWCRC32].mkv
            """

            if not self.video_path:
                return []

            # Remove the existing CRC32 from the source filename.
            #
            # Example:
            #   "My Show_t00 [D6E74213]"
            #
            # becomes:
            #   "My Show_t00"
            base_name = re.sub(
                r"\s*\[[0-9A-Fa-f]{8}\]$",
                "",
                self.video_path.stem,
            )

            renamed_files: list[Path] = []

            for output_file in sorted(output_files):
                # Extract the numeric split number from:
                #
                #   My Show_t00-001.mkv
                #
                match = re.search(
                    r"-(\d{3})$",
                    output_file.stem,
                )

                if not match:
                    self.update_status(
                        f"Unable to determine split number: {output_file.name}"
                    )
                    continue

                split_number = int(match.group(1))

                self.update_status(
                    f"Calculating CRC32: {output_file.name}"
                )

                # CRC calculation can take a while for large MKVs, so run it
                # outside the Textual event loop.
                crc32 = self.calculate_crc32(output_file)

                final_file = (
                    output_file.parent
                    / f"{base_name}-{split_number:03d} [{crc32}].mkv"
                )

                # Avoid accidentally overwriting an existing file.
                if final_file.exists():
                    final_file.unlink()

                output_file.rename(final_file)

                renamed_files.append(final_file)

            return renamed_files

    def build_track_order(self) -> str | None:
        """
        Build the mkvmerge --track-order argument.

        Preserve the original order of every track, while moving the
        selected audio track to the beginning of the audio tracks and
        the selected subtitle track to the beginning of the subtitle
        tracks.
        """

        if not self.all_tracks:
            return None

        # Start with the complete original track order.
        track_order = self.all_tracks.copy()

        # Move the selected audio track to the first audio position.
        if (
            self.change_audio
            and self.selected_audio_track
        ):
            selected_id = self.selected_audio_track.track_id

            # Remove the selected audio track from its current position.
            track_order.remove(selected_id)

            # Find the first remaining audio track.
            first_audio_index = None

            for index, track_id in enumerate(track_order):
                if any(
                    track.track_id == track_id
                    for track in self.audio_tracks
                ):
                    first_audio_index = index
                    break

            if first_audio_index is None:
                # No other audio track exists.
                # Put the selected track back at the end.
                track_order.append(selected_id)
            else:
                track_order.insert(
                    first_audio_index,
                    selected_id,
                )

        # Move the selected subtitle track to the first subtitle position.
        if (
            self.change_subtitles
            and self.selected_subtitle_track
        ):
            selected_id = self.selected_subtitle_track.track_id

            # Remove the selected subtitle track from its current position.
            track_order.remove(selected_id)

            # Find the first remaining subtitle track.
            first_subtitle_index = None

            for index, track_id in enumerate(track_order):
                if any(
                    track.track_id == track_id
                    for track in self.subtitle_tracks
                ):
                    first_subtitle_index = index
                    break

            if first_subtitle_index is None:
                # No other subtitle track exists.
                track_order.append(selected_id)
            else:
                track_order.insert(
                    first_subtitle_index,
                    selected_id,
                )

        # mkvmerge uses source-id:track-id.
        return ",".join(
            f"0:{track_id}"
            for track_id in track_order
        )


    def on_chapter_selected(
        self,
        message: ChapterSelected,
    ) -> None:
        """
        Remember the chapter that was most recently clicked.
        """

        self.preview_chapter_num = message.chap_num

        # Update the buttons.
        self.update_split_button()

    async def get_tracks(self) -> None:
        """
        Read audio and subtitle tracks from the MKV using mkvmerge -J.
        """

        if not self.video_path:
            return

        process = await asyncio.create_subprocess_exec(
            "mkvmerge",
            "-J",
            str(self.video_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        stdout, stderr = await process.communicate()

        if process.returncode != 0:
            error = stderr.decode(
                errors="replace"
            ).strip()

            raise RuntimeError(
                f"mkvmerge track inspection failed: {error}"
            )

        try:
            data = json.loads(
                stdout.decode(
                    errors="replace"
                )
            )
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                f"Unable to parse mkvmerge JSON: {exc}"
            )
        
        self.all_tracks.clear()
        self.audio_tracks.clear()
        self.subtitle_tracks.clear()
        
        audio_mpv_id = 0
        subtitle_mpv_id = 0

        for track in data.get("tracks", []):

            track_id = track.get("id")

            if track_id is None:
                continue

            self.all_tracks.append(track_id)

            track_type = track.get("type")

            if track_type not in ("audio", "subtitles"):
                continue

            properties = track.get("properties", {})

            language = (
                properties.get("language")
                or ""
            )

            name = (
                properties.get("track_name")
                or ""
            )

            codec = (
                track.get("codec")
                or ""
            )


            if track_type == "audio":
                audio_mpv_id += 1
                mpv_track_id = audio_mpv_id

            elif track_type == "subtitles":
                subtitle_mpv_id += 1
                mpv_track_id = subtitle_mpv_id

            
            info = TrackInfo(
                track_id=track_id,
                track_type=track_type,
                language=language,
                name=name,
                codec=codec,
                mpv_track_id=mpv_track_id,
            )

            if track_type == "audio":
                self.audio_tracks.append(info)

            elif track_type == "subtitles":
                self.subtitle_tracks.append(info)

        # Populate the UI.
        self.populate_track_controls()

    def populate_track_controls(self) -> None:
        """
        Populate the audio and subtitle dropdowns.
        """

        audio_select = self.query_one(
            "#audio-select",
            Select,
        )

        subtitle_select = self.query_one(
            "#subtitle-select",
            Select,
        )

        # Build Select options.
        audio_options = [
            (
                track.display_name(),
                track.track_id,
            )
            for track in self.audio_tracks
        ]

        subtitle_options = [
            (
                track.display_name(),
                track.track_id,
            )
            for track in self.subtitle_tracks
        ]

        audio_select.set_options(audio_options)
        subtitle_select.set_options(subtitle_options)

        # Default to the first track of each type.
        if self.audio_tracks:
            self.selected_audio_track = self.audio_tracks[0]

        if self.subtitle_tracks:
            self.selected_subtitle_track = self.subtitle_tracks[0]

        self.update_track_controls()
    
    def update_track_controls(self) -> None:
        """
        Enable or disable track selectors based on the user's toggles.
        """

        audio_select = self.query_one(
            "#audio-select",
            Select,
        )

        subtitle_select = self.query_one(
            "#subtitle-select",
            Select,
        )

        force_subtitles = self.query_one(
            "#force-subtitles",
            Checkbox,
        )

        audio_select.disabled = (
            not self.change_audio
            or not self.audio_tracks
        )

        subtitle_select.disabled = (
            not self.change_subtitles
            or not self.subtitle_tracks
        )

        force_subtitles.disabled = (
            not self.change_subtitles
            or not self.subtitle_tracks
        )

    def on_checkbox_changed(
        self,
        event: Checkbox.Changed,
    ) -> None:
        """
        Handle the audio/subtitle configuration toggles.
        """

        if event.checkbox.id == "change-audio":
            self.change_audio = event.value
            self.update_track_controls()

        elif event.checkbox.id == "change-subtitles":
            self.change_subtitles = event.value
            self.update_track_controls()

        elif event.checkbox.id == "force-subtitles":
            self.force_subtitles = event.value
    def on_select_changed(
        self,
        event: Select.Changed,
    ) -> None:
        """
        Remember the selected audio or subtitle track.
        """

        if event.value is Select.BLANK:
            return

        if event.select.id == "audio-select":
            self.selected_audio_track = next(
                (
                    track
                    for track in self.audio_tracks
                    if track.track_id == event.value
                ),
                None,
            )

        elif event.select.id == "subtitle-select":
            self.selected_subtitle_track = next(
                (
                    track
                    for track in self.subtitle_tracks
                    if track.track_id == event.value
                ),
                None,
            )
    # -----------------------------------------------------------------------
    # UI
    # -----------------------------------------------------------------------

    def compose(self) -> ComposeResult:
        yield Header()

        yield Static(
            "Instructions:\n"
            "• Click a chapter thumbnail to toggle splitting before that chapter.\n"
            "• Chapter 1 (0s) cannot be selected.\n"
            "• Selected chapters are highlighted in red.\n"
            "• Press Split MKV when you are ready.",
            id="instructions",
        )

        yield Label(
            "No video selected",
            id="video-name",
        )
        # -------------------------------------------------------------------
        # Track controls
        # -------------------------------------------------------------------

        with Container(id="track-controls"):

            # Audio controls
            with Vertical(id="audio-controls"):
                yield Checkbox(
                    "Change audio track",
                    id="change-audio",
                    value=False,
                )

                yield Select(
                    [],
                    prompt="Select audio track",
                    id="audio-select",
                    disabled=True,
                )

            # Subtitle controls
            with Vertical(id="subtitle-controls"):
                yield Checkbox(
                    "Change subtitle track",
                    id="change-subtitles",
                    value=False,
                )

                yield Select(
                    [],
                    prompt="Select subtitle track",
                    id="subtitle-select",
                    disabled=True,
                )

                yield Checkbox(
                    "Force selected subtitle",
                    id="force-subtitles",
                    value=False,
                    disabled=True,
                )

        # Scrollable chapter area.
        with VerticalScroll(id="chapters"):
            yield Grid(id="chapter-grid")

        # Bottom controls.
        with Container(id="bottom-bar"):
            yield Label(
                "Waiting for video...",
                id="status",
            )

            yield Button(
                "Open MKV",
                id="select-file-button",
            )

            yield Button(
                "Preview",
                id="preview-button",
                variant="default",
                disabled=True,
            )

            yield Button(
                "Split MKV",
                id="split-button",
                variant="primary",
                disabled=True,
            )

        yield Footer()

    # -----------------------------------------------------------------------
    # Startup
    # -----------------------------------------------------------------------

    def on_mount(self) -> None:
        """
        Determine which MKV to open when the application starts.

        Priority:

        1. MKV supplied on the command line.
        2. Previously opened MKV.
        3. File picker if neither exists.
        """

        # Command-line argument takes priority.
        if self.video_path:
            self.start_processing()
            return

        # Otherwise try the previously opened file.
        last_file = self.load_last_file()

        if last_file:
            self.video_path = last_file
            self.start_processing()
            return

        # Nothing remembered, so show the file picker.
        self.call_after_refresh(self.open_file)

    # -----------------------------------------------------------------------
    # File selection
    # -----------------------------------------------------------------------

    def load_last_file(self) -> Path | None:
        """
        Load the last MKV that was opened.

        Returns None if there is no remembered file or if the remembered
        file no longer exists.
        """

        if not LAST_FILE.exists():
            return None

        try:
            path = Path(
                LAST_FILE.read_text(
                    encoding="utf-8"
                ).strip()
            )

            if path.is_file() and path.suffix.lower() == ".mkv":
                return path.resolve()

        except (OSError, ValueError):
            pass

        return None

    def save_last_file(self, path: Path) -> None:
        """
        Remember the selected MKV for the next application launch.
        """

        try:
            CONFIG_DIR.mkdir(
                parents=True,
                exist_ok=True,
            )

            LAST_FILE.write_text(
                str(path.resolve()),
                encoding="utf-8",
            )

        except OSError as exc:
            # Remembering the file is convenient, but shouldn't prevent
            # the application from working if the config directory can't
            # be written.
            self.update_status(
                f"Warning: couldn't save last file: {exc}"
            )
    @work
    async def open_file(self) -> None:
        """
        Open the Textual filesystem picker.

        textual-fspicker provides the FileOpen dialog for this purpose.
        """

        selected = await self.push_screen_wait(
            FileOpen()
        )

        if not selected:
            return

        selected_path = Path(selected)

        # Only accept MKV files.
        if selected_path.suffix.lower() != ".mkv":
            self.update_status(
                "Please select an MKV file."
            )
            return

        self.video_path = selected_path.resolve()

        # Remember this file for the next launch.
        self.save_last_file(self.video_path)

        self.start_processing()

    # -----------------------------------------------------------------------
    # Initial processing
    # -----------------------------------------------------------------------

    def start_processing(self) -> None:
        """
        Prepare the temporary directory and begin processing the MKV.
        """

        if not self.video_path:
            return

        if not self.video_path.exists():
            self.update_status(
                f"File not found: {self.video_path}"
            )
            return

        # Check that the external tools we need are available.
        required_tools = [
            "mkvextract",
            "mkvmerge",
            "ffmpeg",
            "ffprobe",
        ]

        missing = [
            tool
            for tool in required_tools
            if shutil.which(tool) is None
        ]

        if missing:
            self.update_status(
                "Missing tools: " + ", ".join(missing)
            )
            return

        # Clean up references to the old chapter widgets.
        self.query_one("#chapter-grid", Grid).remove_children()

        # Create a new temporary directory for this video.
        self.temp_dir = Path(
            tempfile.mkdtemp(prefix="mkv_split_")
        )

        self.thumb_dir = self.temp_dir / "thumbs"
        self.chapter_file = self.temp_dir / "chapters.txt"

        self.thumb_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        self.query_one("#video-name", Label).update(
            str(self.video_path)
        )

        self.query_one("#split-button", Button).disabled = True

        # Run all of the expensive preparation work in the background.
        self.prepare_video()

    # -----------------------------------------------------------------------
    # Video preparation worker
    # -----------------------------------------------------------------------

    @work(exclusive=True)
    async def prepare_video(self) -> None:
        """
        Extract chapters, determine video duration, and generate thumbnails.

        This runs in a Textual worker so the UI remains responsive.
        """

        if not self.video_path:
            return

        if not self.chapter_file or not self.thumb_dir:
            return

        try:
            self.update_status(
                "Extracting chapters..."
            )

            await self.extract_chapters()

            self.chapters = self.parse_chapters()

            if not self.chapters:
                self.update_status(
                    "No chapters found."
                )
                return

            self.update_status(
                "Reading audio and subtitle tracks..."
            )

            await self.get_tracks()


            self.update_status(
                "Reading video duration..."
            )

            self.video_duration = await self.get_video_duration()
            self.video_width, self.video_height = await self.get_video_dimensions()

            self.update_status(
                f"Generating thumbnails: 0/{len(self.chapters)}"
            )

            await self.generate_thumbnails()

            self.populate_chapters()

            self.update_status(
                f"Ready - {len(self.chapters)} chapters"
            )

            self.query_one("#split-button", Button).disabled = True

        except Exception as exc:
            self.update_status(
                f"Error: {exc}"
            )

    # -----------------------------------------------------------------------
    # Extract chapters
    # -----------------------------------------------------------------------

    async def extract_chapters(self) -> None:
        """
        Extract the MKV chapter information using mkvextract.
        """

        if not self.video_path or not self.chapter_file:
            return

        process = await asyncio.create_subprocess_exec(
            "mkvextract",
            "chapters",
            str(self.video_path),
            "-s",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        stdout, stderr = await process.communicate()

        if process.returncode != 0:
            error = stderr.decode(
                errors="replace"
            ).strip()

            raise RuntimeError(
                f"mkvextract failed: {error}"
            )

        self.chapter_file.write_text(
            stdout.decode(
                errors="replace"
            ),
            encoding="utf-8",
        )

    # -----------------------------------------------------------------------
    # Parse chapters
    # -----------------------------------------------------------------------

    def parse_chapters(self) -> list[tuple[int, str]]:
        """
        Parse mkvextract's chapter output.

        Expected format:

            CHAPTER01=00:00:00.000
            CHAPTER01NAME=...
            CHAPTER02=00:22:15.000
            ...
        """

        if not self.chapter_file:
            return []

        chapters: list[tuple[int, str]] = []

        for line in self.chapter_file.read_text(
            encoding="utf-8"
        ).splitlines():

            line = line.strip()

            # We only care about timestamp lines.
            if not line.startswith("CHAPTER"):
                continue

            if "NAME" in line:
                continue

            if "=" not in line:
                continue

            left, timestamp = line.split(
                "=",
                1,
            )

            # "CHAPTER01" -> 1
            number_text = left[7:]

            try:
                chap_num = int(number_text)
            except ValueError:
                continue

            chapters.append(
                (
                    chap_num,
                    timestamp.strip(),
                )
            )

        return chapters

    async def get_video_dimensions(self) -> tuple[int, int]:
        """
        Get the video width and height using ffprobe.
        """
        if not self.video_path:
            return 0, 0

        process = await asyncio.create_subprocess_exec(
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "csv=p=0:s=x",
            str(self.video_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        stdout, stderr = await process.communicate()

        if process.returncode != 0:
            error = stderr.decode(errors="replace").strip()
            raise RuntimeError(
                f"ffprobe failed to determine video dimensions: {error}"
            )

        try:
            width, height = stdout.decode().strip().split("x")
            return int(width), int(height)
        except (ValueError, AttributeError):
            raise RuntimeError(
                "Unable to determine video dimensions."
            )

    # -----------------------------------------------------------------------
    # Video duration
    # -----------------------------------------------------------------------

    async def get_video_duration(self) -> float:
        """
        Get the total video duration using ffprobe.
        """

        if not self.video_path:
            return 0.0

        process = await asyncio.create_subprocess_exec(
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(self.video_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        stdout, stderr = await process.communicate()

        if process.returncode != 0:
            error = stderr.decode(
                errors="replace"
            ).strip()

            raise RuntimeError(
                f"ffprobe failed: {error}"
            )

        try:
            return float(
                stdout.decode().strip()
            )
        except ValueError:
            raise RuntimeError(
                "Unable to determine video duration."
            )

    # -----------------------------------------------------------------------
    # Timestamp conversion
    # -----------------------------------------------------------------------

    @staticmethod
    def timestamp_to_seconds(timestamp: str) -> float:
        """
        Convert HH:MM:SS.mmm into seconds.
        """

        hours, minutes, seconds = timestamp.split(":")

        return (
            float(hours) * 3600
            + float(minutes) * 60
            + float(seconds)
        )

    # -----------------------------------------------------------------------
    # Thumbnail generation
    # -----------------------------------------------------------------------

    async def generate_thumbnails(self) -> None:
        """
        Generate one thumbnail for each chapter.

        The thumbnail is taken from the midpoint between the current
        chapter and the next chapter.

        For the final chapter, the midpoint is calculated using the
        actual video duration obtained from ffprobe.
        """

        if not self.video_path or not self.thumb_dir:
            return

        total = len(self.chapters)

        for index, (chap_num, start_time) in enumerate(
            self.chapters
        ):
            start_sec = self.timestamp_to_seconds(
                start_time
            )

            # Determine where this chapter ends.
            if index + 1 < total:
                end_time = self.chapters[index + 1][1]

                end_sec = self.timestamp_to_seconds(
                    end_time
                )

            else:
                # The last chapter ends at the end of the video.
                end_sec = self.video_duration

            # Protect against malformed chapter data.
            if end_sec < start_sec:
                end_sec = start_sec

            # Pick the midpoint of the chapter.
            midpoint = start_sec + (
                (end_sec - start_sec) / 2
            )

            output_file = (
                self.thumb_dir
                / f"Chapter_{chap_num:02}.jpg"
            )

            # Don't regenerate thumbnails that already exist.
            if not output_file.exists():
                process = await asyncio.create_subprocess_exec(
                    "ffmpeg",
                    "-y",
                    "-ss",
                    str(midpoint),
                    "-i",
                    str(self.video_path),
                    "-frames:v",
                    "1",
                    "-vf",
                    "scale=640:-2",
                    "-q:v",
                    "2",
                    str(output_file),
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )

                await process.wait()

            self.update_status(
                f"Generating thumbnails: "
                f"{index + 1}/{total}"
            )

    # -----------------------------------------------------------------------
    # Populate chapter grid
    # -----------------------------------------------------------------------

    def populate_chapters(self) -> None:
        """
        Create the ChapterThumbnail widgets and add them to the grid.
        """

        if not self.thumb_dir:
            return

        grid = self.query_one(
            "#chapter-grid",
            Grid,
        )

        # Remove any old widgets.
        grid.remove_children()

        for chap_num, timestamp in self.chapters:

            thumb_path = (
                self.thumb_dir
                / f"Chapter_{chap_num:02}.jpg"
            )

            grid.mount(
                ChapterThumbnail(
                    chap_num,
                    timestamp,
                    thumb_path,
                    self.video_width,
                    self.video_height
                )
            )

        self.update_split_button()

    # -----------------------------------------------------------------------
    # Selection changes
    # -----------------------------------------------------------------------

    def on_click(
        self,
        event,
    ) -> None:
        """
        Recalculate the Split button state after a chapter is clicked.

        ChapterThumbnail handles its own selection state. This handler
        simply checks whether at least one chapter is selected.
        """

        if isinstance(
            event.widget,
            ChapterThumbnail,
        ):
            self.update_split_button()

    def update_split_button(self) -> None:
        """
        Update the Split and Preview buttons.

        Split is enabled when at least one chapter is selected
        as a split point.

        Preview is enabled when a chapter has been clicked.
        """

        if self.is_splitting:
            return

        selected_chapters = [
            chapter
            for chapter in self.query(ChapterThumbnail)
            if chapter.selected
        ]

        # Split requires at least one selected split point.
        self.query_one(
            "#split-button",
            Button,
        ).disabled = not selected_chapters

        # Preview requires a chapter to have been clicked.
        self.query_one(
            "#preview-button",
            Button,
        ).disabled = self.preview_chapter_num is None

    # -----------------------------------------------------------------------
    # Preview chapter with MPV
    # -----------------------------------------------------------------------
   
    def preview_chapter(self) -> None:
        """
        Open the most recently clicked chapter in mpv.

        If audio/subtitle track changes are enabled, preview using the
        selected tracks.
        """

        if not self.video_path:
            return

        if self.preview_chapter_num is None:
            self.update_status(
                "Select a chapter to preview."
            )
            return

        # Find the chapter widget matching the preview target.
        chapter = next(
            (
                chapter
                for chapter in self.query(ChapterThumbnail)
                if chapter.chap_num == self.preview_chapter_num
            ),
            None,
        )

        if chapter is None:
            self.update_status(
                "Preview chapter not found."
            )
            return

        try:
            start_seconds = self.timestamp_to_seconds(
                chapter.timestamp
            )

            mpv_command = [
                "mpv",
                f"--start={start_seconds}",
            ]

            # ---------------------------------------------------------------
            # Audio track
            # ---------------------------------------------------------------
            #
            # MPV uses --aid for selecting an audio track.
            #
            if (
                self.change_audio
                and self.selected_audio_track
            ):
                mpv_command.append(
                    f"--aid={self.selected_audio_track.mpv_track_id}"
                )

            # ---------------------------------------------------------------
            # Subtitle track
            # ---------------------------------------------------------------
            #
            # MPV uses --sid for selecting a subtitle track.
            #
            if (
                self.change_subtitles
                and self.selected_subtitle_track
            ):
                mpv_command.append(
                    f"--sid={self.selected_subtitle_track.mpv_track_id}"
                )

            # ---------------------------------------------------------------
            # Forced subtitle events
            # ---------------------------------------------------------------
            #
            # This tells MPV to display only the forced events from the
            # selected subtitle stream.
            #
            # if (
            #     self.change_subtitles
            #     and self.selected_subtitle_track
            #     and self.force_subtitles
            # ):
            #     mpv_command.append(
            #         "--sub-forced-events-only=yes"
            #     )

            # Add the video last.
            mpv_command.append(
                str(self.video_path)
            )

            # Launch MPV independently of Textual.
            subprocess.Popen(
                mpv_command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

            self.update_status(
                f"Previewing Chapter {chapter.chap_num} "
                f"at {chapter.timestamp}"
            )

        except FileNotFoundError:
            self.update_status(
                "mpv was not found. Install it with: sudo pacman -S mpv"
            )

        except Exception as exc:
            self.update_status(
                f"Unable to launch mpv: {exc}"
            )

    # -----------------------------------------------------------------------
    # Split button
    # -----------------------------------------------------------------------

    def on_button_pressed(
        self,
        event: Button.Pressed,
    ) -> None:
        """
        Handle buttons in the bottom bar.
        """

        if event.button.id == "split-button":
            self.split_mkv()

        elif event.button.id == "preview-button":
            self.preview_chapter()

        elif event.button.id == "select-file-button":
            self.open_file()

    # -----------------------------------------------------------------------
    # Split MKV
    # -----------------------------------------------------------------------

    def find_split_files(self) -> list[Path]:
        """
        Find the temporary MKV files created by the current split operation.

        Temporary files look like:
            .<original_stem>.split-001.mkv
            .<original_stem>.split-002.mkv
            ...
        """
        if not self.video_path:
            return []

        # Build the expected prefix directly from the source file.
        prefix = f".{self.video_path.stem}.split-".lower()

        parent = self.video_path.parent

        matches = []
        for path in parent.iterdir():
            name = path.name
            name_lower = name.lower()

            if (
                path.is_file()
                and name_lower.startswith(prefix)
                and name_lower.endswith(".mkv")
                and len(name) == len(prefix) + 7   # "001.mkv" is exactly 7 chars
            ):
                # Extra safety: make sure the three characters after the prefix
                # are digits.
                number_part = name[len(prefix):len(prefix)+3]
                if number_part.isdigit():
                    matches.append(path)

        return sorted(matches)

    @work(exclusive=True)
    async def split_mkv_skip_split(self) -> None:
        """
        TEMPORARY: skip the real split and just rename existing temp files.
        """
        if not self.video_path:
            return

        if self.is_splitting:
            return

        self.is_splitting = True

        split_button = self.query_one("#split-button", Button)
        split_button.disabled = True
        split_button.label = "Renaming..."

        # Still set the pattern so find_split_files works
        # (even though we won't actually call mkvmerge)
        self.split_output_pattern = (
            self.video_path.parent
            / f".{self.video_path.stem}.split-%03d.mkv"
        )

        self.update_status("Looking for existing split files...")

        try:
            output_files = self.find_split_files()

            if not output_files:
                self.update_status(
                    "No temporary split files found."
                )
            else:
                self.update_status(
                    f"Found {len(output_files)} files - calculating CRC32..."
                )

                renamed_files = await asyncio.to_thread(
                    self.rename_split_files,
                    output_files,
                )

                if renamed_files:
                    self.update_status(
                        f"Rename complete: {len(renamed_files)} files created."
                    )
                else:
                    self.update_status(
                        "Files found but could not be renamed."
                    )

        except Exception as exc:
            self.update_status(f"Rename failed: {exc}")

        finally:
            self.is_splitting = False
            split_button.label = "Split MKV"
            self.update_split_button()

    @work(exclusive=True)
    async def split_mkv(self) -> None:
        """
        Split the MKV using the selected chapter numbers.

        Temporary output files are created next to the source MKV.
        After splitting, each file is renamed using the original filename,
        split number, and a newly calculated CRC32:

            video-001 [A1B2C3D4].mkv
            video-002 [E5F67890].mkv
            video-003 [12345678].mkv
        """

        if not self.video_path:
            return

        if self.is_splitting:
            return

        selected_chapters = [
            str(chapter.chap_num)
            for chapter in self.query(
                ChapterThumbnail
            )
            if chapter.selected
        ]

        if not selected_chapters:
            self.update_status(
                "No chapters selected."
            )
            return

        self.is_splitting = True

        split_button = self.query_one(
            "#split-button",
            Button,
        )

        split_button.disabled = True
        split_button.label = "Splitting..."

        # Use a temporary output name while mkvmerge is running.
        # The files are renamed after the split and their CRC32 values
        # are calculated.
        self.split_output_pattern = (
            self.video_path.parent
            / f".{self.video_path.stem}.split-%03d.mkv"
        )

        command = [
            "mkvmerge",
            "-o",
            str(self.split_output_pattern),
        ]

        # Apply the requested track ordering.
        track_order = self.build_track_order()

        if track_order:
            command.extend([
                "--track-order",
                track_order,
            ])

        # Force the selected subtitle when requested.
        if (
            self.change_subtitles
            and self.selected_subtitle_track
            and self.force_subtitles
        ):
            command.extend([
                "--forced-display-flag",
                f"{self.selected_subtitle_track.track_id}:1",
            ])

        # -------------------------------------------------------------------
        # Set default audio track
        # -------------------------------------------------------------------
        #
        # Moving a track to the first audio position does not necessarily
        # make it the player's default. Explicitly set the selected track
        # as default and clear the default flag from the other audio tracks.
        #
        if (
            self.change_audio
            and self.selected_audio_track
        ):
            selected_id = self.selected_audio_track.track_id

            for track in self.audio_tracks:
                command.extend([
                    "--default-track-flag",
                    f"{track.track_id}:{1 if track.track_id == selected_id else 0}",
                ])


        # -------------------------------------------------------------------
        # Set default subtitle track
        # -------------------------------------------------------------------
        #
        # Do the same for subtitles when subtitle track changing is enabled.
        #
        if (
            self.change_subtitles
            and self.selected_subtitle_track
        ):
            selected_id = self.selected_subtitle_track.track_id

            for track in self.subtitle_tracks:
                command.extend([
                    "--default-track-flag",
                    f"{track.track_id}:{1 if track.track_id == selected_id else 0}",
                ])


        # -------------------------------------------------------------------
        # Clear forced flags from other subtitle tracks
        # -------------------------------------------------------------------
        #
        # If we're explicitly controlling the subtitle track, make sure an
        # old forced flag on another subtitle doesn't interfere with playback.
        #
        if (
            self.change_subtitles
            and self.selected_subtitle_track
        ):
            selected_id = self.selected_subtitle_track.track_id

            for track in self.subtitle_tracks:
                if track.track_id == selected_id:
                    # The selected track was already handled above if the
                    # Force checkbox is enabled.
                    continue

                command.extend([
                    "--forced-display-flag",
                    f"{track.track_id}:0",
                ])

        # Chapter splitting.
        command.extend([
            "--split",
            f"chapters:{','.join(selected_chapters)}",
            str(self.video_path),
        ])

        self.update_status(
            "Splitting MKV..."
        )

        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )

            # mkvmerge doesn't provide a particularly convenient
            # machine-readable progress stream here, but reading its
            # output gives us useful status information and prevents
            # the process pipe from filling up.
            while True:
                line = await process.stdout.readline()

                if not line:
                    break

                text = line.decode(
                    errors="replace"
                ).strip()

                if text:
                    self.update_status(
                        text
                    )

            return_code = await process.wait()

            if return_code == 0:
                output_files = self.find_split_files()

                if not output_files:
                    self.update_status(
                        "Split completed, but no output files were found."
                    )
                else:
                    self.update_status(
                        f"Split complete - calculating CRC32 for "
                        f"{len(output_files)} files..."
                    )

                    renamed_files = await asyncio.to_thread(
                        self.rename_split_files,
                        output_files,
                    )

                    if renamed_files:
                        self.update_status(
                            f"Split complete: {len(renamed_files)} files created."
                        )
                    else:
                        self.update_status(
                            "Split completed, but output files could not be renamed."
                        )
            else:
                self.update_status(
                    f"mkvmerge failed with exit code "
                    f"{return_code}"
                )

        except Exception as exc:
            self.update_status(
                f"Split failed: {exc}"
            )

        finally:
            self.is_splitting = False

            split_button.label = "Split MKV"

            self.update_split_button()

    # -----------------------------------------------------------------------
    # Status helper
    # -----------------------------------------------------------------------

    def update_status(self, message: str) -> None:
        """
        Update the status label and its tooltip.
        """
        try:
            status = self.query_one("#status", Label)
            status.update(message)
            # Show the full message as a wrapping tooltip
            status.tooltip = message
        except Exception:
            # The UI may not have mounted yet.
            pass


    # -----------------------------------------------------------------------
    # Keyboard actions
    # -----------------------------------------------------------------------

    def action_split(self) -> None:
        """
        Handle the S keyboard shortcut.
        """

        if not self.is_splitting:
            self.split_mkv()
            
    def action_preview(self) -> None:
        """
        Handle the P keyboard shortcut.
        """

        if not self.is_splitting:
            self.preview_chapter()
            

    def action_open_file(self) -> None:
        """
        Handle the O keyboard shortcut.
        """

        if not self.is_splitting:
            self.open_file()
    
    def action_open_folder(self) -> None:
        """
        Open the folder containing the current MKV in the default
        graphical file manager.
        """

        if not self.video_path:
            self.update_status(
                "No video selected."
            )
            return

        folder = self.video_path.parent

        try:
            subprocess.Popen(
                [
                    "xdg-open",
                    str(folder),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

            self.update_status(
                f"Opened folder: {folder}"
            )

        except FileNotFoundError:
            self.update_status(
                "xdg-open was not found."
            )

        except Exception as exc:
            self.update_status(
                f"Unable to open folder: {exc}"
            )

    # -----------------------------------------------------------------------
    # Cleanup
    # -----------------------------------------------------------------------

    def on_unmount(self) -> None:
        """
        Remove the temporary thumbnail directory when the application exits.
        """

        if self.temp_dir and self.temp_dir.exists():
            shutil.rmtree(
                self.temp_dir,
                ignore_errors=True,
            )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    """
    Application entry point.

    A video can optionally be supplied as the first command-line argument.
    """

    video_path = None

    if len(sys.argv) > 1:
        video_path = sys.argv[1]

    app = MKVSplitterApp(
        video_path=video_path
    )

    app.run()


if __name__ == "__main__":
    main()