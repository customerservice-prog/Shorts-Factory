"""A full-length, opt-in watermark for authorized bulk MP4 sources."""
from pathlib import Path
from threading import Lock
from branding import brand_path

_logo_lock = Lock()


def bajo_mundo_logo() -> Path:
    # Reuse the studio's original, edge-matted logo, not a new wordmark.
    with _logo_lock:
        path = brand_path("bajo-mundo")
        if not path or not path.is_file():
            raise ValueError("Bajo Mundo TV logo is unavailable.")
        return path


def watermark_command(source: Path, logo: Path, output: Path) -> list[str]:
    # The static image's last frame is repeated for the entire source.
    # Bound both width and height so the watermark fits portrait and landscape.
    # FFmpeg auto-rotates the source before filtering. Audio is copied after the
    # converter's existing AAC compatibility checks; never cut the timeline.
    graph = (
        "[1:v]format=rgba,colorchannelmixer=aa=0.85[mark];"
        "[mark][0:v]scale2ref=w='max(1,min(iw*0.20,ih*0.18*mdar))':"
        "h=ow/mdar[logo][video];"
        "[video][logo]overlay=x='max(0,W-w-max(4,W*0.025))':"
        "y='max(0,H-h-max(4,H*0.025))':eof_action=repeat,"
        "pad=ceil(iw/2)*2:ceil(ih/2)*2[out]"
    )
    return ["ffmpeg","-hide_banner","-nostdin","-loglevel","error","-nostats",
            "-progress","pipe:1","-y","-filter_complex_threads","1",
            "-i",str(source),"-i",str(logo),"-filter_complex",graph,
            "-map","[out]","-map","0:a:0?","-c:v","libx264",
            "-preset","veryfast","-crf","20","-pix_fmt","yuv420p","-threads","2",
            "-c:a","copy","-movflags","+faststart",str(output)]
