from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
import wave

@dataclass(frozen=True)
class StanzaTiming:
    start: float
    end: float


def read_poem_stanzas(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError(f"Poem file is empty: {path}")

    raw_stanzas = [chunk.strip() for chunk in text.replace("\r\n", "\n").split("\n\n")]
    stanzas = [chunk for chunk in raw_stanzas if chunk]
    if not stanzas:
        raise ValueError(f"No stanzas found in poem file: {path}")
    return stanzas


def detect_audio_duration(path: Path) -> float | None:
    if path.suffix.lower() == ".wav":
        with wave.open(str(path), "rb") as wav_file:
            frames = wav_file.getnframes()
            frame_rate = wav_file.getframerate()
            if frame_rate <= 0:
                return None
            return frames / frame_rate

    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None

    result = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return None
    try:
        return float(result.stdout.strip())
    except ValueError:
        return None


def estimate_timings(stanzas: list[str], total_duration: float) -> list[StanzaTiming]:
    weights = [max(1, len(" ".join(stanza.split()))) for stanza in stanzas]
    total_weight = sum(weights)

    timings: list[StanzaTiming] = []
    cursor = 0.0
    for index, weight in enumerate(weights):
        stanza_duration = total_duration * (weight / total_weight)
        end = total_duration if index == len(weights) - 1 else cursor + stanza_duration
        timings.append(StanzaTiming(start=round(cursor, 3), end=round(end, 3)))
        cursor = end
    return timings


def load_timings(path: Path, stanza_count: int) -> list[StanzaTiming]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("Timing file must be a JSON array.")
    if len(data) != stanza_count:
        raise ValueError(
            f"Timing count mismatch: poem has {stanza_count} stanzas but timing file has {len(data)} entries."
        )

    timings: list[StanzaTiming] = []
    previous_end = 0.0
    for index, entry in enumerate(data, start=1):
        if not isinstance(entry, dict):
            raise ValueError(f"Timing entry {index} must be an object.")
        start = float(entry["start"])
        end = float(entry["end"])
        if start < 0 or end <= start:
            raise ValueError(f"Timing entry {index} must satisfy 0 <= start < end.")
        if start < previous_end:
            raise ValueError(f"Timing entry {index} overlaps the previous stanza.")
        timings.append(StanzaTiming(start=start, end=end))
        previous_end = end
    return timings


def write_template(path: Path, stanzas: list[str], timings: Iterable[StanzaTiming]) -> None:
    payload = []
    for stanza, timing in zip(stanzas, timings):
        payload.append(
            {
                "start": timing.start,
                "end": timing.end,
                "stanza": stanza,
            }
        )
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")


def format_sass_time(seconds: float) -> str:
    total_centiseconds = int(round(seconds * 100))
    hours, remainder = divmod(total_centiseconds, 360000)
    minutes, remainder = divmod(remainder, 6000)
    secs, centis = divmod(remainder, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def sass_escape(text: str) -> str:
    escaped = text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}")
    return escaped.replace("\n", r"\N")


def build_sass_subtitles(
    stanzas: list[str],
    timings: list[StanzaTiming],
    width: int,
    height: int,
    font_name: str,
    font_size: int,
) -> str:
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Active,{font_name},{font_size},&H00F7F7F7,&H0039A7FF,&H00202020,&H64000000,0,0,0,0,100,100,0,0,1,3,0,2,90,90,90,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    for stanza, timing in zip(stanzas, timings):
        text = sass_escape(stanza)
        lead_in = r"{\an2\q2\fad(250,250)}"
        events.append(
            "Dialogue: 0,{start},{end},Active,,0,0,0,,{effect}{text}".format(
                start=format_sass_time(timing.start),
                end=format_sass_time(timing.end),
                effect=lead_in,
                text=text,
            )
        )
    return header + "\n".join(events) + "\n"


def render_video(
    image_path: Path,
    audio_path: Path,
    subtitle_path: Path,
    output_path: Path,
    width: int,
    height: int,
    fps: int,
    blur: float,
) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg was not found on PATH.")

    subtitle_filename = subtitle_path.as_posix()
    for old, new in (
        ("\\", r"\\"),
        (":", r"\:"),
        (",", r"\,"),
        ("'", r"\'"),
        ("[", r"\["),
        ("]", r"\]"),
    ):
        subtitle_filename = subtitle_filename.replace(old, new)

    filters = [
        f"scale={width}:{height}:force_original_aspect_ratio=decrease",
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black",
    ]
    if blur > 0:
        filters.append(f"gblur=sigma={blur}")
    filters.append(f"subtitles=filename='{subtitle_filename}'")
    vf = ",".join(filters)
    command = [
        ffmpeg,
        "-y",
        "-loop",
        "1",
        "-i",
        str(image_path),
        "-i",
        str(audio_path),
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-tune",
        "stillimage",
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(fps),
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-shortest",
        str(output_path),
    ]
    result = subprocess.run(command, text=True, capture_output=True, check=False)
    if result.returncode != 0:
        message = result.stderr.strip() or result.stdout.strip() or "ffmpeg failed."
        raise RuntimeError(message)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Create a video with a static image, poem audio, and stanza-by-stanza subtitles."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    template_parser = subparsers.add_parser(
        "template",
        help="Generate a JSON timing template for the poem stanzas.",
    )
    template_parser.add_argument("--poem", required=True, type=Path, help="Path to the poem text file.")
    template_parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="Path to write the timing template JSON.",
    )
    template_parser.add_argument(
        "--audio",
        type=Path,
        help="Optional audio file used to estimate stanza durations.",
    )
    template_parser.add_argument(
        "--duration",
        type=float,
        help="Fallback total audio duration in seconds if audio duration cannot be detected.",
    )

    render_parser = subparsers.add_parser(
        "render",
        help="Render the final video from image, audio, poem text, and stanza timings.",
    )
    render_parser.add_argument("--image", required=True, type=Path, help="Background image path.")
    render_parser.add_argument("--audio", required=True, type=Path, help="Narration audio path.")
    render_parser.add_argument("--poem", required=True, type=Path, help="Poem text file path.")
    render_parser.add_argument("--timings", required=True, type=Path, help="JSON timing file path.")
    render_parser.add_argument("--output", required=True, type=Path, help="Output MP4 path.")
    render_parser.add_argument("--width", type=int, default=1920, help="Video width. Default: 1920.")
    render_parser.add_argument("--height", type=int, default=1080, help="Video height. Default: 1080.")
    render_parser.add_argument("--fps", type=int, default=30, help="Video fps. Default: 30.")
    render_parser.add_argument("--font", default="Georgia", help="Subtitle font name.")
    render_parser.add_argument("--font-size", type=int, default=48, help="Subtitle font size.")
    render_parser.add_argument(
        "--blur",
        type=float,
        default=0.0,
        help="Gaussian blur sigma for the background image. Default: 0.",
    )

    return parser


def run_template(args: argparse.Namespace) -> int:
    stanzas = read_poem_stanzas(args.poem)

    total_duration = None
    if args.audio:
        total_duration = detect_audio_duration(args.audio)
    if total_duration is None and args.duration is not None:
        total_duration = args.duration
    if total_duration is None:
        raise ValueError(
            "Could not determine audio duration. Pass --audio with a readable file or provide --duration."
        )

    timings = estimate_timings(stanzas, total_duration)
    write_template(args.output, stanzas, timings)
    print(f"Wrote timing template to {args.output}")
    return 0


def run_render(args: argparse.Namespace) -> int:
    stanzas = read_poem_stanzas(args.poem)
    timings = load_timings(args.timings, len(stanzas))

    with tempfile.TemporaryDirectory(prefix="poem-video-") as temp_dir:
        subtitle_path = Path(temp_dir) / "subtitles.ass"
        subtitle_text = build_sass_subtitles(
            stanzas=stanzas,
            timings=timings,
            width=args.width,
            height=args.height,
            font_name=args.font,
            font_size=args.font_size,
        )
        subtitle_path.write_text(subtitle_text, encoding="utf-8")
        render_video(
            image_path=args.image,
            audio_path=args.audio,
            subtitle_path=subtitle_path,
            output_path=args.output,
            width=args.width,
            height=args.height,
            fps=args.fps,
            blur=args.blur,
        )

    print(f"Wrote video to {args.output}")
    return 0


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    try:
        if args.command == "template":
            return run_template(args)
        if args.command == "render":
            return run_render(args)
        raise ValueError(f"Unsupported command: {args.command}")
    except (ValueError, RuntimeError, FileNotFoundError, json.JSONDecodeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
