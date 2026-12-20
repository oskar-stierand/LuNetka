"""Cut the 15-second promo video from the recordings, the overlays and (later) the people clips.

    python3 tools/video/edit.py --rec REC --ov OV --out OUT [--format wide,tall]
        [--people-wide a.mp4,b.mp4,c.mp4] [--people-tall a.mp4,b.mp4,c.mp4] [--music track.mp3]

REC: tools/video/record.mjs's output (REC/<format>/<scene>/frames.txt + marks.json);
OV: tools/video/overlays.mjs's output. Without people clips the three opening shots are
grey stand-ins (slate-N.png), so the timing can be judged before the clips exist. A
people clip is scaled to fill the frame and its first 1.5 s (after --people-skip) is used.

The timeline (seconds):
    0.0–1.5  person 1   "Something just went down."
    1.5–3.0  person 2   "At home?"
    3.0–4.5  person 3   "At work?"
    4.5–7.0  the map    "See your whole network. Live."
    7.0–9.5  the outage "Know what broke — and when."   (sped up to fit)
    9.5–12   the AI     "Just ask."                       (sped up to fit)
    12–15    end card   logo, lunetka.com

Needs ffmpeg. Writes OUT/lunetka-15s-<format>.mp4 (H.264, 30 fps, AAC; silent audio
without --music, so every platform takes it).
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

FPS = 30
SIZE = {"wide": (1920, 1080), "tall": (1080, 1920)}
PEOPLE_S = 1.5
APP_S = 2.5
END_S = 3.0


def run(cmd: list[str]) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *cmd], check=True)


ENC = ["-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p", "-r", str(FPS), "-an"]


def caption_chain(src: str, ov_index: int, dur: float) -> str:
    """[src] with the caption image (input `ov_index`) faded in over it."""
    return (f"[{ov_index}:v]format=rgba,fade=in:st=0:d=0.15:alpha=1,fade=out:st={dur - 0.12:.2f}:d=0.12:alpha=1[cap];"
            f"[{src}][cap]overlay=format=auto:shortest=1[v]")


def app_segment(scene_dir: Path, start: float, end: float, dur: float, cap: Path, size, out: Path) -> None:
    speed = (end - start) / dur
    w, h = size
    fc = (f"[0:v]trim=start={start:.3f}:end={end:.3f},setpts=(PTS-STARTPTS)/{speed:.4f},fps={FPS},"
          f"scale={w}:{h}:flags=lanczos,setsar=1,tpad=stop_mode=clone:stop_duration=0.5,trim=duration={dur}[a];" + caption_chain("a", 1, dur))
    run(["-f", "concat", "-safe", "0", "-i", str(scene_dir / "frames.txt"),
         "-loop", "1", "-t", f"{dur}", "-i", str(cap),
         "-filter_complex", fc, "-map", "[v]", "-t", f"{dur}", *ENC, str(out)])


def people_segment(clip: Path | None, slate: Path, skip: float, cap: Path, size, out: Path) -> None:
    w, h = size
    if clip:
        src = ["-ss", f"{skip}", "-t", f"{PEOPLE_S}", "-i", str(clip)]
        fit = f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},setsar=1,fps={FPS}"
    else:
        src = ["-loop", "1", "-t", f"{PEOPLE_S}", "-i", str(slate)]
        fit = f"scale={w}:{h},setsar=1,fps={FPS}"
    fc = f"[0:v]{fit},tpad=stop_mode=clone:stop_duration=0.5,trim=duration={PEOPLE_S},setpts=PTS-STARTPTS[a];" + caption_chain("a", 1, PEOPLE_S)
    run([*src, "-loop", "1", "-t", f"{PEOPLE_S}", "-i", str(cap),
         "-filter_complex", fc, "-map", "[v]", "-t", f"{PEOPLE_S}", *ENC, str(out)])


def end_segment(card: Path, size, out: Path) -> None:
    w, h = size
    # a slow push-in from 100 % to 104 %, faded in from black
    frames = int(END_S * FPS)
    fc = (f"[0:v]scale={w * 2}:{h * 2},zoompan=z='1+0.04*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
          f":d={frames}:s={w}x{h}:fps={FPS},fade=in:st=0:d=0.35,setsar=1[v]")
    run(["-loop", "1", "-framerate", str(FPS), "-t", f"{END_S}", "-i", str(card),
         "-filter_complex", fc, "-map", "[v]", "-t", f"{END_S}", *ENC, str(out)])


def build(fmt: str, rec: Path, ov: Path, people: list[Path | None], skip: float, music: Path | None,
          out: Path, tmp: Path) -> Path:
    size = SIZE[fmt]
    o = ov / fmt
    parts = []
    for i in range(3):
        p = tmp / f"{fmt}-p{i + 1}.mp4"
        people_segment(people[i], o / f"slate-{i + 1}.png", skip, o / f"cap-{i + 1}.png", size, p)
        parts.append(p)

    marks = {s: json.loads((rec / fmt / s / "marks.json").read_text()) for s in ("map", "outage", "ai")}
    m = marks["map"]
    map_start = m["pan"] - 0.2 if "pan" in m else 1.0
    outage = marks["outage"]
    ai = marks["ai"]
    cuts = [
        ("map", map_start, map_start + APP_S, 4),
        ("outage", outage["red"] - 0.4, outage["bell"] + 1.3, 5),
        # the end of the typing, then the answer, readable for about a second
        ("ai", ai["sent"] - 0.5, ai["answered"] + 1.5, 6),
    ]
    for scene, a, b, cap in cuts:
        p = tmp / f"{fmt}-{scene}.mp4"
        app_segment(rec / fmt / scene, a, b, APP_S, o / f"cap-{cap}.png", size, p)
        parts.append(p)
    p = tmp / f"{fmt}-end.mp4"
    end_segment(o / "end.png", size, p)
    parts.append(p)

    lst = tmp / f"{fmt}.txt"
    lst.write_text("".join(f"file '{x}'\n" for x in parts))
    total = 3 * PEOPLE_S + 3 * APP_S + END_S
    dest = out / f"lunetka-15s-{fmt}.mp4"
    audio = (["-i", str(music)] if music else ["-f", "lavfi", "-t", f"{total}", "-i", "anullsrc=r=48000:cl=stereo"])
    afilter = (["-af", f"afade=out:st={total - 1.2}:d=1.2"] if music else [])
    run(["-f", "concat", "-safe", "0", "-i", str(lst), *audio,
         "-map", "0:v", "-map", "1:a", "-c:v", "copy", *afilter, "-c:a", "aac", "-b:a", "192k",
         "-t", f"{total}", "-movflags", "+faststart", str(dest)])
    return dest


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--rec", type=Path, required=True)
    ap.add_argument("--ov", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--format", default="wide,tall")
    ap.add_argument("--people-wide", default="")
    ap.add_argument("--people-tall", default="")
    ap.add_argument("--people-skip", type=float, default=0.5, help="seconds skipped at a people clip's start")
    ap.add_argument("--music", type=Path)
    args = ap.parse_args()
    if not shutil.which("ffmpeg"):
        raise SystemExit("ffmpeg is needed (brew install ffmpeg)")
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as t:
        for fmt in args.format.split(","):
            given = [Path(x) for x in getattr(args, f"people_{fmt}").split(",") if x]
            people = (given + [None, None, None])[:3]
            print(build(fmt, args.rec, args.ov, people, args.people_skip, args.music, args.out, Path(t)))


if __name__ == "__main__":
    main()
