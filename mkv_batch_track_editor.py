#!/usr/bin/env python3

"""
MKV Batch Track Editor - Textual version

Select a folder of MKV files and apply the same audio/subtitle track
configuration to every file.

Requirements:
    - Python 3.12+
    - textual
    - textual-image
    - textual-fspicker
    - ffmpeg
    - ffprobe
    - mkvmerge

Usage:
    python mkv_batch_track_editor.py /path/to/folder
    python mkv_batch_track_editor.py /path/to/video.mkv

If a video is supplied, all MKVs in its parent directory are loaded.
"""

import asyncio
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from textual import work
from textual.app import App, ComposeResult
from textual.containers import Vertical, VerticalScroll, Grid, Container
from textual.widgets import Button, Checkbox, Footer, Header, Label, Select, Static

from textual_image.widget import AutoImage
from textual_image.renderable import Image
from textual_fspicker import FileOpen


CONFIG_DIR = Path.home() / ".config" / "mkv_batch_track_editor"
LAST_FOLDER = CONFIG_DIR / "last_folder.conf"
THUMBNAIL_HEIGHT = 4
GRID_COLUMNS = 4

CONFIG_DIR.mkdir(parents=True, exist_ok=True)


class TrackInfo:
    """Information about an MKV audio or subtitle track."""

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
        self.mpv_track_id = mpv_track_id

    def display_name(self) -> str:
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


class VideoThumbnail(Static):
    """Displays one thumbnail representing an MKV file."""

    DEFAULT_CSS = """
    VideoThumbnail {
        layout: vertical;
        width: auto;
        height: auto;
        min-height: 10;
        border: solid $primary 40%;
        padding: 1;
        margin: 1;
        background: $surface;
        align: center middle;
    }

    VideoThumbnail:hover {
        border: solid $accent;
        background: $boost;
    }

    VideoThumbnail.selected {
        border: solid $error;
        background: $error 20%;
    }

    VideoThumbnail .thumbnail {
        width: 100%;
        height: 4;
        content-align: center middle;
    }

    VideoThumbnail .video-label {
        width: 100%;
        height: auto;
        min-height: 2;
        content-align: center middle;
        text-align: center;
        padding: 0 1;
        text-wrap: wrap;
    }
    """

    def __init__(
        self,
        video_path: Path,
        image_path: Path,
        video_width: int,
        video_height: int,
    ) -> None:
        super().__init__()

        self.video_path = video_path
        self.image_path = image_path

        if self.image_path.exists():
            self.tooltip = Image(self.image_path)

        if video_height:
            self.thumbnail_width = int(
                THUMBNAIL_HEIGHT
                * video_width
                / video_height
            ) * 3
        else:
            self.thumbnail_width = 12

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
            self.video_path.name,
            classes="video-label",
        )

    def on_mount(self) -> None:
        self.styles.width = self.thumbnail_width


class MKVBatchTrackEditorApp(App[None]):
    """Main Textual application."""

    TITLE = "MKV Batch Track Editor"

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

    #folder-name {
        width: 100%;
        height: auto;
        min-height: 1;
        padding: 0 2 1 2;
        color: $text-muted;
        text-wrap: wrap;
    }

    #videos {
        height: 1fr;
        width: 100%;
        border: solid $panel;
        margin: 0 1;
        overflow-y: auto;
    }

    #video-grid {
        width: 100%;
        height: auto;
        grid-size: 4;
        grid-gutter: 1;
        padding: 1;
        align: center top;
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

    #audio-select,
    #subtitle-select {
        width: 100%;
        margin-top: 1;
    }

    #force-subtitles {
        margin-top: 1;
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

    Button {
        min-width: 15;
    }

    #apply-button {
        width: 20;
    }

    #open-button {
        width: 20;
        margin-right: 1;
    }

    Tooltip {
        max-width: 100%;
    }
    """

    BINDINGS = [
        ("q", "quit", "Quit"),
        ("a", "apply", "Apply"),
        ("p", "preview", "Preview"),
        ("o", "open_folder", "Open Folder"),
    ]

    def __init__(self, path: str | Path | None = None) -> None:
        super().__init__()

        self.input_path = Path(path).resolve() if path else None
        self.folder_path: Path | None = None
        self.video_files: list[Path] = []

        self.temp_dir: Path | None = None
        self.thumb_dir: Path | None = None

        self.video_dimensions: dict[Path, tuple[int, int]] = {}

        self.all_tracks: list[int] = []
        self.audio_tracks: list[TrackInfo] = []
        self.subtitle_tracks: list[TrackInfo] = []

        self.selected_audio_track: TrackInfo | None = None
        self.selected_subtitle_track: TrackInfo | None = None

        self.change_audio = False
        self.change_subtitles = False
        self.force_subtitles = False

        self.is_processing = False
        self.preview_path: Path | None = None

    # ------------------------------------------------------------------
    # Track inspection
    # ------------------------------------------------------------------

    async def inspect_tracks(
        self,
        video_path: Path,
    ) -> tuple[list[int], list[TrackInfo], list[TrackInfo]]:
        """Read the complete track layout from one MKV."""

        process = await asyncio.create_subprocess_exec(
            "mkvmerge",
            "-J",
            str(video_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        stdout, stderr = await process.communicate()

        if process.returncode != 0:
            error = stderr.decode(errors="replace").strip()
            raise RuntimeError(
                f"mkvmerge track inspection failed for {video_path.name}: {error}"
            )

        try:
            data = json.loads(stdout.decode(errors="replace"))
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                f"Unable to parse mkvmerge JSON for {video_path.name}: {exc}"
            ) from exc

        all_tracks: list[int] = []
        audio_tracks: list[TrackInfo] = []
        subtitle_tracks: list[TrackInfo] = []

        audio_mpv_id = 0
        subtitle_mpv_id = 0

        for track in data.get("tracks", []):
            track_id = track.get("id")

            if track_id is None:
                continue

            all_tracks.append(track_id)

            track_type = track.get("type")

            if track_type not in ("audio", "subtitles"):
                continue

            properties = track.get("properties", {})

            language = properties.get("language") or ""
            name = properties.get("track_name") or ""
            codec = track.get("codec") or ""

            if track_type == "audio":
                audio_mpv_id += 1
                mpv_track_id = audio_mpv_id
            else:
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
                audio_tracks.append(info)
            else:
                subtitle_tracks.append(info)

        return all_tracks, audio_tracks, subtitle_tracks

    def track_layout_matches(
        self,
        reference: tuple[list[int], list[TrackInfo], list[TrackInfo]],
        current: tuple[list[int], list[TrackInfo], list[TrackInfo]],
    ) -> bool:
        """Check that the audio/subtitle track layout matches the reference."""

        _, ref_audio, ref_subtitles = reference
        _, cur_audio, cur_subtitles = current

        if len(ref_audio) != len(cur_audio):
            return False

        if len(ref_subtitles) != len(cur_subtitles):
            return False

        for ref, cur in zip(ref_audio, cur_audio):
            if (
                ref.track_id != cur.track_id
                or ref.track_type != cur.track_type
            ):
                return False

        for ref, cur in zip(ref_subtitles, cur_subtitles):
            if (
                ref.track_id != cur.track_id
                or ref.track_type != cur.track_type
            ):
                return False

        return True

    def populate_track_controls(self) -> None:
        audio_select = self.query_one("#audio-select", Select)
        subtitle_select = self.query_one("#subtitle-select", Select)

        audio_select.set_options([
            (track.display_name(), track.track_id)
            for track in self.audio_tracks
        ])

        subtitle_select.set_options([
            (track.display_name(), track.track_id)
            for track in self.subtitle_tracks
        ])

        self.selected_audio_track = (
            self.audio_tracks[0] if self.audio_tracks else None
        )
        self.selected_subtitle_track = (
            self.subtitle_tracks[0] if self.subtitle_tracks else None
        )

        self.update_track_controls()

    def update_track_controls(self) -> None:
        audio_select = self.query_one("#audio-select", Select)
        subtitle_select = self.query_one("#subtitle-select", Select)
        force_subtitles = self.query_one("#force-subtitles", Checkbox)

        audio_select.disabled = (
            not self.change_audio or not self.audio_tracks
        )
        subtitle_select.disabled = (
            not self.change_subtitles or not self.subtitle_tracks
        )
        force_subtitles.disabled = (
            not self.change_subtitles or not self.subtitle_tracks
        )

    def on_checkbox_changed(
        self,
        event: Checkbox.Changed,
    ) -> None:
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

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def compose(self) -> ComposeResult:
        yield Header()

        yield Static(
            "Instructions:\n"
            "• Select the audio and/or subtitle track to apply to all MKVs.\n"
            "• The files are expected to have the same track layout.\n"
            "• Hover a thumbnail to view the larger image.\n"
            "• Press Apply Changes when you are ready.",
            id="instructions",
        )

        yield Label(
            "No folder selected",
            id="folder-name",
        )

        with Container(id="track-controls"):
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

        with VerticalScroll(id="videos"):
            yield Grid(id="video-grid")

        with Container(id="bottom-bar"):
            yield Label("Waiting for folder...", id="status")

            yield Button(
                "Open Folder",
                id="open-button",
            )

            yield Button(
                "Preview",
                id="preview-button",
                disabled=True,
            )

            yield Button(
                "Apply Changes",
                id="apply-button",
                variant="primary",
                disabled=True,
            )

        yield Footer()

    # ------------------------------------------------------------------
    # Startup / folder selection
    # ------------------------------------------------------------------

    def on_mount(self) -> None:
        if self.input_path:
            self.load_input_path(self.input_path)
            return

        last_folder = self.load_last_folder()

        if last_folder:
            self.load_input_path(last_folder)
            return

        self.call_after_refresh(self.open_folder)

    def load_last_folder(self) -> Path | None:
        if not LAST_FOLDER.exists():
            return None

        try:
            path = Path(
                LAST_FOLDER.read_text(encoding="utf-8").strip()
            )

            if path.is_dir():
                return path.resolve()

        except (OSError, ValueError):
            pass

        return None

    def save_last_folder(self, path: Path) -> None:
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            LAST_FOLDER.write_text(
                str(path.resolve()),
                encoding="utf-8",
            )
        except OSError as exc:
            self.update_status(
                f"Warning: couldn't save last folder: {exc}"
            )

    @work
    async def open_folder(self) -> None:
        """
        Select an MKV. All MKVs in its containing folder are then loaded.

        This keeps the picker compatible with the existing textual-fspicker
        FileOpen workflow while making the selected folder the batch scope.
        """

        selected = await self.push_screen_wait(FileOpen())

        if not selected:
            return

        selected_path = Path(selected)

        if selected_path.suffix.lower() != ".mkv":
            self.update_status("Please select an MKV file.")
            return

        self.load_input_path(selected_path.parent)

    def load_input_path(self, path: Path) -> None:
        if path.is_file():
            folder = path.parent
        else:
            folder = path

        if not folder.is_dir():
            self.update_status(f"Folder not found: {folder}")
            return

        self.folder_path = folder.resolve()
        self.save_last_folder(self.folder_path)

        self.video_files = sorted(
            (
                p for p in self.folder_path.iterdir()
                if p.is_file() and p.suffix.lower() == ".mkv"
            ),
            key=lambda p: p.name.lower(),
        )

        self.query_one("#video-grid", Grid).remove_children()
        self.query_one("#apply-button", Button).disabled = True
        self.query_one("#preview-button", Button).disabled = True

        if not self.video_files:
            self.query_one("#folder-name", Label).update(
                str(self.folder_path)
            )
            self.update_status("No MKV files found.")
            return

        self.query_one("#folder-name", Label).update(
            f"{self.folder_path} — {len(self.video_files)} MKV files"
        )

        self.prepare_batch()

    # ------------------------------------------------------------------
    # Video information / thumbnails
    # ------------------------------------------------------------------

    async def get_video_dimensions(
        self,
        video_path: Path,
    ) -> tuple[int, int]:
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
            str(video_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        stdout, stderr = await process.communicate()

        if process.returncode != 0:
            error = stderr.decode(errors="replace").strip()
            raise RuntimeError(
                f"ffprobe failed for {video_path.name}: {error}"
            )

        try:
            width, height = stdout.decode().strip().split("x")
            return int(width), int(height)
        except ValueError as exc:
            raise RuntimeError(
                f"Unable to determine dimensions for {video_path.name}."
            ) from exc

    async def get_video_duration(
        self,
        video_path: Path,
    ) -> float:
        process = await asyncio.create_subprocess_exec(
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(video_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        stdout, stderr = await process.communicate()

        if process.returncode != 0:
            error = stderr.decode(errors="replace").strip()
            raise RuntimeError(
                f"ffprobe failed for {video_path.name}: {error}"
            )

        try:
            return float(stdout.decode().strip())
        except ValueError as exc:
            raise RuntimeError(
                f"Unable to determine duration for {video_path.name}."
            ) from exc

    async def generate_thumbnail(
        self,
        video_path: Path,
        output_file: Path,
    ) -> None:
        """
        Generate a thumbnail from the middle of the video.
        """

        duration = await self.get_video_duration(video_path)

        midpoint = duration / 2

        process = await asyncio.create_subprocess_exec(
            "ffmpeg",
            "-y",
            "-ss",
            str(midpoint),
            "-i",
            str(video_path),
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

        if process.returncode != 0 or not output_file.exists():
            raise RuntimeError(
                f"Unable to generate thumbnail for {video_path.name}"
            )

    @work(exclusive=True)
    async def prepare_batch(self) -> None:
        if not self.folder_path or not self.video_files:
            return

        required_tools = [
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

        self.is_processing = True

        try:
            self.query_one("#apply-button", Button).disabled = True

            self.temp_dir = Path(
                tempfile.mkdtemp(prefix="mkv_batch_track_editor_")
            )
            self.thumb_dir = self.temp_dir / "thumbs"
            self.thumb_dir.mkdir(parents=True, exist_ok=True)

            reference = None

            for index, video_path in enumerate(self.video_files, 1):
                self.update_status(
                    f"Inspecting {index}/{len(self.video_files)}: "
                    f"{video_path.name}"
                )

                dimensions = await self.get_video_dimensions(video_path)
                self.video_dimensions[video_path] = dimensions

                if reference is None:
                    reference = await self.inspect_tracks(video_path)

                    (
                        self.all_tracks,
                        self.audio_tracks,
                        self.subtitle_tracks,
                    ) = reference

                    self.populate_track_controls()
                else:
                    current = await self.inspect_tracks(video_path)

                    if not self.track_layout_matches(reference, current):
                        self.update_status(
                            f"Track layout mismatch: {video_path.name}"
                        )
                        #  continue

                thumbnail = self.thumb_dir / f"{video_path.stem}.jpg"

                if not thumbnail.exists():
                    self.update_status(
                        f"Generating thumbnail {index}/{len(self.video_files)}: "
                        f"{video_path.name}"
                    )
                    await self.generate_thumbnail(
                        video_path,
                        thumbnail,
                    )

            self.populate_videos()

            self.query_one("#apply-button", Button).disabled = (
                not self.video_files
                or not self.audio_tracks
                and not self.subtitle_tracks
            )

            self.update_status(
                f"Ready - {len(self.video_files)} MKV files"
            )

        except Exception as exc:
            self.update_status(f"Error: {exc}")

        finally:
            self.is_processing = False

    def populate_videos(self) -> None:
        if not self.thumb_dir:
            return

        grid = self.query_one("#video-grid", Grid)
        grid.remove_children()

        for index, video_path in enumerate(self.video_files, 1):
            thumbnail = self.thumb_dir / f"{video_path.stem}.jpg"
            width, height = self.video_dimensions.get(
                video_path,
                (16, 9),
            )

            grid.mount(
                VideoThumbnail(
                    video_path,
                    thumbnail,
                    width,
                    height,
                )
            )

    # ------------------------------------------------------------------
    # Preview
    # ------------------------------------------------------------------

    def on_click(self, event) -> None:
        if isinstance(event.widget, VideoThumbnail):
            self.preview_path = event.widget.video_path
            self.query_one("#preview-button", Button).disabled = False

    def preview_video(self) -> None:
        if not self.preview_path:
            self.update_status("Select a video thumbnail to preview.")
            return

        command = ["mpv"]

        if self.change_audio and self.selected_audio_track:
            command.append(
                f"--aid={self.selected_audio_track.mpv_track_id}"
            )

        if self.change_subtitles and self.selected_subtitle_track:
            command.append(
                f"--sid={self.selected_subtitle_track.mpv_track_id}"
            )

        command.append(str(self.preview_path))

        try:
            subprocess.Popen(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

            self.update_status(
                f"Previewing {self.preview_path.name}"
            )

        except FileNotFoundError:
            self.update_status(
                "mpv was not found. Install it with: sudo pacman -S mpv"
            )
        except Exception as exc:
            self.update_status(
                f"Unable to launch mpv: {exc}"
            )

    # ------------------------------------------------------------------
    # Batch remux
    # ------------------------------------------------------------------

    def build_track_order(self) -> str | None:
        """
        Preserve the complete source track order while moving the selected
        audio/subtitle tracks to the beginning of their respective groups.
        """

        if not self.all_tracks:
            return None

        track_order = self.all_tracks.copy()

        if self.change_audio and self.selected_audio_track:
            selected_id = self.selected_audio_track.track_id
            track_order.remove(selected_id)

            first_audio_index = next(
                (
                    index
                    for index, track_id in enumerate(track_order)
                    if any(
                        track.track_id == track_id
                        for track in self.audio_tracks
                    )
                ),
                None,
            )

            if first_audio_index is None:
                track_order.append(selected_id)
            else:
                track_order.insert(first_audio_index, selected_id)

        if self.change_subtitles and self.selected_subtitle_track:
            selected_id = self.selected_subtitle_track.track_id
            track_order.remove(selected_id)

            first_subtitle_index = next(
                (
                    index
                    for index, track_id in enumerate(track_order)
                    if any(
                        track.track_id == track_id
                        for track in self.subtitle_tracks
                    )
                ),
                None,
            )

            if first_subtitle_index is None:
                track_order.append(selected_id)
            else:
                track_order.insert(first_subtitle_index, selected_id)

        return ",".join(
            f"0:{track_id}"
            for track_id in track_order
        )

    async def process_video(
        self,
        video_path: Path,
        output_path: Path,
    ) -> None:
        """Remux one MKV using the selected track configuration."""

        command = [
            "mkvmerge",
            "-o",
            str(output_path),
        ]

        track_order = self.build_track_order()

        if track_order:
            command.extend([
                "--track-order",
                track_order,
            ])

        if self.change_audio and self.selected_audio_track:
            selected_id = self.selected_audio_track.track_id

            for track in self.audio_tracks:
                command.extend([
                    "--default-track-flag",
                    f"{track.track_id}:"
                    f"{1 if track.track_id == selected_id else 0}",
                ])

        if self.change_subtitles and self.selected_subtitle_track:
            selected_id = self.selected_subtitle_track.track_id

            for track in self.subtitle_tracks:
                command.extend([
                    "--default-track-flag",
                    f"{track.track_id}:"
                    f"{1 if track.track_id == selected_id else 0}",
                ])

            for track in self.subtitle_tracks:
                command.extend([
                    "--forced-display-flag",
                    f"{track.track_id}:"
                    f"{1 if (
                        track.track_id == selected_id
                        and self.force_subtitles
                    ) else 0}",
                ])

        command.append(str(video_path))

        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )

        while True:
            line = await process.stdout.readline()

            if not line:
                break

            text = line.decode(errors="replace").strip()

            if text:
                self.update_status(text)

        return_code = await process.wait()

        if return_code != 0:
            raise RuntimeError(
                f"mkvmerge failed for {video_path.name} "
                f"with exit code {return_code}"
            )

    @work(exclusive=True)
    async def apply_changes(self) -> None:
        if not self.video_files:
            return

        if not self.change_audio and not self.change_subtitles:
            self.update_status(
                "Enable audio and/or subtitle changes first."
            )
            return

        if self.is_processing:
            return

        self.is_processing = True

        apply_button = self.query_one("#apply-button", Button)
        apply_button.disabled = True
        apply_button.label = "Processing..."

        temp_output_dir = Path(
            tempfile.mkdtemp(prefix="mkv_batch_output_")
        )

        try:
            total = len(self.video_files)

            for index, video_path in enumerate(self.video_files, 1):
                self.update_status(
                    f"Processing {index}/{total}: {video_path.name}"
                )

                temp_output = (
                    temp_output_dir / video_path.name
                )

                await self.process_video(
                    video_path,
                    temp_output,
                )

                # Replace the original only after mkvmerge succeeds.
                temp_output.replace(video_path)

                self.update_status(
                    f"Completed {index}/{total}: {video_path.name}"
                )

            self.update_status(
                f"Complete - {total} files updated."
            )

        except Exception as exc:
            self.update_status(
                f"Batch processing failed: {exc}"
            )

        finally:
            shutil.rmtree(
                temp_output_dir,
                ignore_errors=True,
            )

            self.is_processing = False
            apply_button.label = "Apply Changes"
            apply_button.disabled = False

    # ------------------------------------------------------------------
    # Buttons / actions
    # ------------------------------------------------------------------

    def on_button_pressed(
        self,
        event: Button.Pressed,
    ) -> None:
        if event.button.id == "apply-button":
            self.apply_changes()
        elif event.button.id == "preview-button":
            self.preview_video()
        elif event.button.id == "open-button":
            self.open_folder()

    def action_apply(self) -> None:
        if not self.is_processing:
            self.apply_changes()

    def action_preview(self) -> None:
        if not self.is_processing:
            self.preview_video()

    def action_open_folder(self) -> None:
        if not self.is_processing:
            self.open_folder()

    # ------------------------------------------------------------------
    # Status / cleanup
    # ------------------------------------------------------------------

    def update_status(self, message: str) -> None:
        try:
            status = self.query_one("#status", Label)
            status.update(message)
            status.tooltip = message
        except Exception:
            pass

    def on_unmount(self) -> None:
        if self.temp_dir and self.temp_dir.exists():
            shutil.rmtree(
                self.temp_dir,
                ignore_errors=True,
            )


def main() -> None:
    input_path = None

    if len(sys.argv) > 1:
        input_path = sys.argv[1]

    app = MKVBatchTrackEditorApp(
        path=input_path,
    )

    app.run()


if __name__ == "__main__":
    main()
