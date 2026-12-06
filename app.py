from __future__ import annotations

import csv
import logging
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from starlette.background import BackgroundTask

APP_DIR = Path(__file__).resolve().parent
MAX_FRAMES = 20_000
MAX_VIDEO_DURATION_SECONDS = 4 * 60 * 60
MAX_VIDEO_SIZE_BYTES = 400 * 1024 * 1024
DOWNLOAD_TIMEOUT_SECONDS = 30 * 60
ALLOWED_HOSTS = {
    "youtube.com", "www.youtube.com", "m.youtube.com",
    "music.youtube.com", "youtu.be", "www.youtube-nocookie.com",
    "youtube-nocookie.com",
}

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("youtube-frame-extractor")

app = FastAPI(
    title="YouTube Frame Extractor",
    description="Estrae fotogrammi da video YouTube accessibili pubblicamente.",
    version="1.0.0",
)


def validate_youtube_url(raw_url: str) -> str:
    value = (raw_url or "").strip()
    if not value:
        raise ValueError("Inserisci un link YouTube.")
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Il link deve iniziare con https:// e puntare a YouTube.")
    host = parsed.hostname.lower().rstrip(".")
    if host not in ALLOWED_HOSTS:
        raise ValueError("Sono accettati soltanto link di YouTube e youtu.be.")
    if parsed.username or parsed.password or parsed.port not in (None, 80, 443):
        raise ValueError("Il link YouTube non è valido.")
    return value


def find_downloaded_video(folder: Path) -> Path:
    candidates = [
        p for p in folder.glob("video.*")
        if p.is_file() and not p.name.endswith((".part", ".ytdl"))
    ]
    if not candidates:
        raise RuntimeError("YouTube non ha restituito un file video scaricabile.")
    return max(candidates, key=lambda p: p.stat().st_size)


def ffmpeg_executable() -> str:
    executable = shutil.which("ffmpeg")
    if not executable:
        raise RuntimeError("FFmpeg non è installato. Segui le istruzioni nel README.")
    return executable


def extract_frames(video_path: Path, output_dir: Path, mode: str, interval: float, image_format: str) -> list[float]:
    ffmpeg = ffmpeg_executable()
    extension = "jpg" if image_format == "jpg" else "png"
    output_pattern = str(output_dir / f"frame_%06d.{extension}")
    if mode == "interval":
        filter_expression = f"fps=1/{interval:.6f},showinfo"
    elif mode == "all":
        filter_expression = "showinfo"
    else:
        raise ValueError("Modalità di estrazione non valida.")

    command = [
        ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "info",
        "-i", str(video_path), "-map", "0:v:0",
        "-an", "-sn", "-dn", "-vf", filter_expression,
        "-frames:v", str(MAX_FRAMES + 1), "-vsync", "0",
    ]
    if image_format == "jpg":
        command += ["-q:v", "2"]
    command += [output_pattern]

    log_path = output_dir / "ffmpeg.log"
    try:
        with log_path.open("w", encoding="utf-8", errors="replace") as log_file:
            completed = subprocess.run(
                command, stdout=subprocess.DEVNULL, stderr=log_file,
                check=False, timeout=DOWNLOAD_TIMEOUT_SECONDS,
            )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Estrazione interrotta: il video ha richiesto troppo tempo.") from exc

    images = sorted(output_dir.glob(f"frame_*.{extension}"))
    if completed.returncode != 0 and not images:
        details = log_path.read_text(encoding="utf-8", errors="replace")[-1600:]
        logger.error("FFmpeg failed: %s", details)
        raise RuntimeError("Non è stato possibile estrarre i fotogrammi. Controlla che il video contenga immagini.")
    if not images:
        raise RuntimeError("Non è stato trovato alcun fotogramma nel video.")
    if len(images) > MAX_FRAMES or completed.returncode != 0:
        raise RuntimeError(
            f"Il video supera il limite di sicurezza di {MAX_FRAMES:,} fotogrammi. "
            "Usa la modalità a intervalli più ampi oppure modifica MAX_FRAMES in app.py."
        )

    log_text = log_path.read_text(encoding="utf-8", errors="replace")
    timestamps = [float(match) for match in re.findall(r"pts_time:([0-9]+(?:\.[0-9]+)?)", log_text)]
    if len(timestamps) != len(images):
        timestamps = (
            [index * interval for index in range(len(images))]
            if mode == "interval" else [float(index) for index in range(len(images))]
        )
    return timestamps[:len(images)]


def format_timestamp(seconds: float) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}-{minutes:02d}-{whole_seconds:02d}.{millis:03d}"


def explain_ytdlp_error(exc: Exception) -> str:
    """Translate common yt-dlp failures without labelling every failure a restriction."""
    raw = re.sub(r"\s+", " ", str(exc)).strip()
    lowered = raw.casefold()

    if any(term in lowered for term in (
        "javascript runtime", "js challenge", "jsinterp", "ejs", "deno",
    )):
        return (
            "Problema del runtime JavaScript usato da yt-dlp. "
            "Controlla nei log Render che Deno ed yt-dlp-ejs siano installati. "
            f"Dettaglio tecnico: {raw[:450]}"
        )

    if any(term in lowered for term in (
        "po_token", "po token", "proof of origin", "sign in to confirm you're not a bot",
        "confirm you’re not a bot", "verify you are human",
    )):
        return (
            "YouTube sta chiedendo una verifica aggiuntiva alla richiesta proveniente dal server. "
            "Questo non dimostra che il video sia privato o bloccato nell'app YouTube. "
            "L'app non tenta di aggirare verifiche, login o protezioni. "
            f"Dettaglio tecnico: {raw[:450]}"
        )

    if "429" in lowered or "too many requests" in lowered:
        return (
            "YouTube ha limitato temporaneamente le richieste provenienti dal server (HTTP 429). "
            "Riprova più tardi. Non è una prova che il video sia soggetto a restrizioni."
        )

    if "403" in lowered or "forbidden" in lowered:
        return (
            "YouTube ha rifiutato la richiesta del server (HTTP 403). "
            "Può dipendere dai controlli applicati all'indirizzo IP del server o al flusso richiesto; "
            "non significa necessariamente che il video sia privato."
        )

    if any(term in lowered for term in (
        "private video", "video is private", "members-only", "members only",
        "age-restricted", "confirm your age", "not available in your country",
        "geo restricted", "geo-restricted",
    )):
        return (
            "YouTube segnala una limitazione specifica del contenuto (privacy, età, abbonamento "
            "o area geografica). L'app non aggira queste limitazioni. "
            f"Dettaglio tecnico: {raw[:450]}"
        )

    if "unsupported url" in lowered:
        return "Il formato del link non è supportato da yt-dlp. Incolla il link completo del video YouTube."

    if not raw:
        raw = exc.__class__.__name__
    return (
        "yt-dlp non è riuscito a scaricare il video. Non possiamo concludere che sia soggetto "
        f"a restrizioni. Dettaglio tecnico: {raw[:450]}"
    )


def cleanup_directory(path: str) -> None:
    shutil.rmtree(path, ignore_errors=True)


@app.get("/", response_class=HTMLResponse)
def home() -> str:
    return (APP_DIR / "index.html").read_text(encoding="utf-8")


@app.get("/health")
def health() -> dict[str, str | bool]:
    """Lightweight deployment check, including the media tools required at runtime."""
    try:
        from yt_dlp.version import __version__ as yt_dlp_version
    except Exception:
        yt_dlp_version = "unavailable"
    return {
        "status": "ok",
        "yt_dlp_version": yt_dlp_version,
        "deno_available": shutil.which("deno") is not None,
        "ffmpeg_available": shutil.which("ffmpeg") is not None,
    }


@app.post("/api/extract")
def extract(
    url: str = Form(""),
    video_file: UploadFile | None = File(None),
    mode: str = Form("interval"),
    interval: float = Form(1.0),
    image_format: str = Form("jpg"),
):
    try:
        safe_url = validate_youtube_url(url) if (url or "").strip() else ""
        if not safe_url and video_file is None:
            raise ValueError("Incolla un link YouTube oppure carica un file video.")
        if safe_url and video_file is not None:
            raise ValueError("Scegli una sola sorgente: link YouTube oppure file video.")
        if video_file is not None:
            original_name = Path(video_file.filename or "").name
            suffix = Path(original_name).suffix.lower()
            if suffix not in {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".mpeg", ".mpg"}:
                raise ValueError("Formato video non supportato. Usa MP4, MOV, MKV, WEBM o AVI.")
        if mode not in {"interval", "all"}:
            raise ValueError("Seleziona una modalità di estrazione valida.")
        if not (0.25 <= interval <= 60):
            raise ValueError("L'intervallo deve essere compreso tra 0,25 e 60 secondi.")
        if image_format not in {"jpg", "png"}:
            raise ValueError("Formato immagine non valido.")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    work_dir = Path(tempfile.mkdtemp(prefix="youtube-frames-"))
    download_dir = work_dir / "download"
    frames_dir = work_dir / "frames"
    download_dir.mkdir()
    frames_dir.mkdir()
    archive_path = work_dir / "fotogrammi-youtube.zip"

    try:
        if video_file is not None:
            original_name = Path(video_file.filename or "video.mp4").name
            suffix = Path(original_name).suffix.lower()
            video_path = download_dir / f"video{suffix}"
            with video_path.open("wb") as destination:
                shutil.copyfileobj(video_file.file, destination)
            file_size = video_path.stat().st_size
            if file_size == 0:
                raise RuntimeError("Il file caricato è vuoto.")
            if file_size > MAX_VIDEO_SIZE_BYTES:
                raise RuntimeError("Il file supera il limite di 400 MB previsto per il piano gratuito.")
            probe = subprocess.run(
                [
                    "ffprobe", "-v", "error", "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1", str(video_path),
                ],
                capture_output=True, text=True, timeout=30, check=False,
            )
            try:
                duration = float(probe.stdout.strip())
            except (TypeError, ValueError):
                raise RuntimeError("Il file caricato non sembra essere un video valido.")
            if duration > MAX_VIDEO_DURATION_SECONDS:
                raise RuntimeError("Per sicurezza, l'app accetta video fino a 4 ore.")
            title = Path(original_name).stem or "video-caricato"
        else:
            ydl_options = {
                "outtmpl": str(download_dir / "video.%(ext)s"),
                "format": "bv*+ba/b",
                "merge_output_format": "mp4",
                "noplaylist": True,
                "quiet": True,
                "no_warnings": False,
                "ignoreerrors": False,
                "socket_timeout": 30,
                "retries": 2,
                "fragment_retries": 2,
                "max_filesize": MAX_VIDEO_SIZE_BYTES,
            }
            try:
                import yt_dlp
                with yt_dlp.YoutubeDL(ydl_options) as ydl:
                    info = ydl.extract_info(safe_url, download=True)
            except Exception as exc:
                logger.exception("yt-dlp download failed")
                raise RuntimeError(explain_ytdlp_error(exc)) from exc

            if not info:
                raise RuntimeError("YouTube non ha restituito informazioni sul video.")
            duration = float(info.get("duration") or 0)
            if duration and duration > MAX_VIDEO_DURATION_SECONDS:
                raise RuntimeError("Per sicurezza, l'app accetta video fino a 4 ore.")
            video_path = find_downloaded_video(download_dir)
            if video_path.stat().st_size > MAX_VIDEO_SIZE_BYTES:
                raise RuntimeError("Il video supera il limite di sicurezza di 400 MB.")
            title = str(info.get("title") or "video-youtube")

        timestamps = extract_frames(video_path, frames_dir, mode, interval, image_format)
        safe_title = re.sub(r"[^\w.-]+", "_", title, flags=re.UNICODE).strip("._")[:70] or "video"
        manifest_path = frames_dir / "manifest.csv"
        with manifest_path.open("w", newline="", encoding="utf-8-sig") as manifest_file:
            writer = csv.writer(manifest_file)
            writer.writerow(["numero", "timestamp_secondi", "timestamp", "file"])
            images = sorted(frames_dir.glob(f"frame_*.{image_format}"))
            for index, (image_path, timestamp) in enumerate(zip(images, timestamps), 1):
                writer.writerow([index, f"{timestamp:.3f}", format_timestamp(timestamp), image_path.name])

        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=4) as archive:
            for image_path in sorted(frames_dir.glob(f"frame_*.{image_format}")):
                archive.write(image_path, arcname=image_path.name)
            archive.write(manifest_path, arcname="manifest.csv")

        return FileResponse(
            archive_path,
            media_type="application/zip",
            filename=f"{safe_title}-fotogrammi.zip",
            headers={
                "X-Frames-Count": str(len(timestamps)),
                "Access-Control-Expose-Headers": "X-Frames-Count, Content-Disposition",
            },
            background=BackgroundTask(cleanup_directory, str(work_dir)),
        )
    except HTTPException:
        cleanup_directory(str(work_dir))
        raise
    except Exception as exc:
        cleanup_directory(str(work_dir))
        message = str(exc) if isinstance(exc, (ValueError, RuntimeError)) else "Errore durante l'elaborazione del video."
        logger.exception("Extraction failed")
        raise HTTPException(status_code=422, detail=message) from exc
