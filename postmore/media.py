"""Measure a recording on the server, because dubbing is billed by its length."""

import re
import subprocess

import imageio_ffmpeg  # ships its own ffmpeg binary, so nothing needs installing on the host

_CLOCK = r"(\d+):(\d\d):(\d\d(?:\.\d+)?)"


def _seconds(match: tuple[str, str, str]) -> float:
    return int(match[0]) * 3600 + int(match[1]) * 60 + float(match[2])


def duration(path: str, stop_after: int) -> float | None:
    """Length in seconds, or None if this is not a readable recording with sound.

    Reads the actual packets as well as the header, since the header can be missing or wrong.
    Reading stops shortly after `stop_after`, so a huge file cannot tie up the server.
    """
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-nostdin",
        "-protocol_whitelist", "file",  # a crafted playlist must not make us fetch URLs
        "-i", path, "-map", "0:v?", "-map", "0:a:0", "-c", "copy", "-t", str(stop_after + 5), "-f", "null", "-",
    ]
    try:
        run = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=60)
    except subprocess.TimeoutExpired:
        return None
    if run.returncode != 0:
        return None
    found = re.findall(r"Duration: " + _CLOCK, run.stderr) + re.findall(r"time=" + _CLOCK, run.stderr)
    return max(map(_seconds, found)) if found else None
