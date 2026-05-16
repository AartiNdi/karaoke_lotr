## Python Poem Video Script

The repository also includes a standalone Python script at `poem_video.py` for creating a video from:
- one background image,
- one audio recording of you reciting the poem,
- one poem text file with stanzas separated by blank lines,
- one JSON timing file that says when each stanza starts and ends.

### Timing template

Generate a starter timing file:

```bash
python3 poem_video.py template \
  --poem poem.txt \
  --audio narration.wav \
  --output timings.json
```

This estimates stanza lengths from the text. You should then open `timings.json` and correct the `start` and `end` values so they match your narration.

Example `timings.json`:

```json
[
  {
    "start": 0.0,
    "end": 6.4,
    "stanza": "First stanza text"
  },
  {
    "start": 6.4,
    "end": 12.1,
    "stanza": "Second stanza text"
  }
]
```

### Render video

```bash
python3 poem_video.py render \
  --image background.jpg \
  --audio narration.wav \
  --poem poem.txt \
  --timings timings.json \
  --output poem-video.mp4
```

Optional render settings:
- `--width 1080 --height 1920` for vertical video
- `--font "Helvetica"`
- `--font-size 56`
- `--blur 12` to lightly blur the background image before subtitles are added

### Requirements

- Python 3.11+
- `ffmpeg` available on `PATH`
- `ffprobe` on `PATH` if you want automatic duration detection for non-WAV audio during `template`

The current machine’s `ffmpeg` install is broken because it is missing `libvmaf`, so rendering will fail here until that local install is fixed.

Ensure that ffmpeg includes libvmap and ```ffmpeg -filters 2>&1 | grep subtitles``` gives the output that includes "ass" and "subtitles".
To fix the unavailability of subtitles filter, run the following commands

```bash
brew install libass
brew uninstall ffmpeg
brew tap homebrew-ffmpeg/ffmpeg
brew install homebrew-ffmpeg/ffmpeg/ffmpeg
hash -r
which ffmpeg
ffmpeg -version
ffmpeg -filters 2>&1 | grep -E 'subtitles| ass '
```

### Script flowchart

```mermaid
flowchart TD
    A["Start: run `python3 poem_video.py ...`"] --> B["main()"]
    B --> C["build_parser()"]
    C --> D["parse_args()"]
    D --> E{"args.command value?"}

    E -->|"`template` from `python3 poem_video.py template ...`"| F["run_template(args)"]
    E -->|"`render` from `python3 poem_video.py render ...`"| G["run_render(args)"]

    F --> H["read_poem_stanzas(args.poem)"]
    H --> I{"Audio duration available?"}
    I -->|"audio provided"| J["detect_audio_duration(args.audio)"]
    I -->|"no audio"| K["use args.duration"]
    J --> L{"Duration found?"}
    K --> L
    L -->|"no"| M["raise ValueError"]
    L -->|"yes"| N["estimate_timings(stanzas, total_duration)"]
    N --> O["write_template(args.output, stanzas, timings)"]
    O --> P["print success message"]
    P --> Q["return 0"]

    G --> R["read_poem_stanzas(args.poem)"]
    R --> S["load_timings(args.timings, len(stanzas))"]
    S --> T["create temporary directory"]
    T --> U["build_ass_subtitles(...)"]
    U --> V["write subtitles.ass"]
    V --> W["render_video(...)"]
    W --> X{"ffmpeg succeeded?"}
    X -->|"no"| Y["raise RuntimeError"]
    X -->|"yes"| Z["print success message"]
    Z --> AA["return 0"]

    M --> AB["main() catches error"]
    Y --> AB
    AB --> AC["print error to stderr"]
    AC --> AD["return 1"]
```
