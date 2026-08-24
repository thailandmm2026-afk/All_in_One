# ============================================================
# All-in-One Video Downloader Bot
# Facebook + YouTube + Pinterest + TikTok
# Built with Pyrogram | Faster downloads | @KMM_MOD1
# ============================================================

import os
import re
import io
import json
import time
import random
import asyncio
import tempfile
import subprocess
import shutil
from concurrent.futures import ThreadPoolExecutor

import requests
from pyrogram import Client, filters
from pyrogram.types import (
    Message,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    CallbackQuery,
)
from pyrogram.errors import FloodWait

try:
    import yt_dlp
except ImportError:
    yt_dlp = None

try:
    from pinterest_downloader import Pinterest
    pinterest = Pinterest()
except Exception:
    pinterest = None

# ──────────────────────────────────────────────
# Configuration
# ──────────────────────────────────────────────
API_ID = int(os.environ.get("API_ID", 31606811))
API_HASH = os.environ.get("API_HASH", "36e6d64e83ee00422c8ba535a60eaa99")
BOT_TOKEN = os.environ.get("BOT_TOKEN", "8791808618:AAGp-0II0M8JCfCWjTAl5jWypKi1qq9kWaA")

if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN environment variable is required")

OUTPUT_FOLDER = "downloads"
os.makedirs(OUTPUT_FOLDER, exist_ok=True)

CREDIT = "@KMM_MOD1"
COOKIES_FILE = "cookies.txt"

# Larger chunks + connection reuse for speed
SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
})

app = Client(
    "all_in_one_bot",
    api_id=API_ID,
    api_hash=API_HASH,
    bot_token=BOT_TOKEN,
)

_executor = ThreadPoolExecutor(max_workers=4)

# ──────────────────────────────────────────────
# Shared utilities
# ──────────────────────────────────────────────
def human_size(num: float) -> str:
    for unit in ["B", "KB", "MB", "GB"]:
        if num < 1024:
            return f"{num:.2f} {unit}"
        num /= 1024
    return f"{num:.2f} TB"


def progress_bar(current: int, total: int, width: int = 10) -> str:
    if total == 0:
        return "░" * width
    filled = int(width * current / total)
    return f"[{'█' * filled}{'░' * (width - filled)}] {current / total * 100:.1f}%"


_last_edit: dict[int, float] = {}


async def safe_edit(msg: Message, text: str, min_interval: float = 1.8) -> None:
    now = time.time()
    if now - _last_edit.get(msg.id, 0) < min_interval:
        return
    _last_edit[msg.id] = now
    try:
        await msg.edit_text(text)
    except FloodWait as e:
        await asyncio.sleep(e.value)
    except Exception:
        pass


def make_upload_cb(status_msg: Message, loop: asyncio.AbstractEventLoop):
    last = [0.0]

    def cb(current: int, total: int):
        now = time.time()
        if now - last[0] < 2.0:
            return
        last[0] = now
        bar = progress_bar(current, total)
        text = (
            f"📤 **Telegram သို့ ပေးပို့နေပါသည်...**\n"
            f"{bar}\n"
            f"`{human_size(current)} / {human_size(total)}`\n\n"
            f"— {CREDIT}"
        )
        asyncio.run_coroutine_threadsafe(
            safe_edit(status_msg, text, min_interval=0), loop
        )

    return cb


def extract_thumbnail(video_path: str, thumb_path: str) -> bool:
    try:
        probe = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                video_path,
            ],
            capture_output=True, text=True, timeout=30,
        )
        duration = float(probe.stdout.strip() or "10")
        seek = random.uniform(duration * 0.10, duration * 0.80)
        subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-ss", str(seek), "-i", video_path,
                "-vframes", "1", "-vf", "scale=320:-1", "-y", thumb_path,
            ],
            timeout=30, check=True,
        )
        return os.path.exists(thumb_path)
    except Exception:
        return False


def get_video_metadata(video_path: str) -> tuple[int, int, int]:
    try:
        dur = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                video_path,
            ],
            capture_output=True, text=True, timeout=30,
        )
        duration = int(float(dur.stdout.strip() or "0"))
    except Exception:
        duration = 0

    try:
        dim = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=width,height",
                "-of", "csv=p=0",
                video_path,
            ],
            capture_output=True, text=True, timeout=30,
        )
        w, h = dim.stdout.strip().split(",")
        width, height = int(w), int(h)
    except Exception:
        width, height = 1280, 720
    return duration, width, height


# ──────────────────────────────────────────────
# URL detectors
# ──────────────────────────────────────────────
FB_PATTERN = re.compile(
    r"(https?://)?(www\.)?(facebook\.com|fb\.watch|fb\.com)/\S+",
    re.IGNORECASE,
)
YT_PATTERN = re.compile(
    r"(https?://)?(www\.)?(youtube\.com|youtu\.be|youtube-nocookie\.com)/\S+",
    re.IGNORECASE,
)
PINTEREST_PATTERN = re.compile(
    r"(https?://(?:www\.)?(?:pin\.it|pinterest\.[a-z.]+)/(?:pin/)?[^\s]+)",
    re.IGNORECASE,
)
TIKTOK_PATTERN = re.compile(
    r"(https?://[^\s]*tiktok\.com[^\s]+)",
    re.IGNORECASE,
)


def detect_platform(text: str) -> tuple[str | None, str | None]:
    if not text:
        return None, None
    m = FB_PATTERN.search(text)
    if m:
        return "facebook", m.group(0)
    m = YT_PATTERN.search(text)
    if m:
        return "youtube", m.group(0)
    m = PINTEREST_PATTERN.search(text)
    if m:
        return "pinterest", m.group(1)
    m = TIKTOK_PATTERN.search(text)
    if m:
        return "tiktok", m.group(1)
    return None, None


# ──────────────────────────────────────────────
# Facebook – faster concurrent stream download
# ──────────────────────────────────────────────
FETCH_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
}

DOWNLOAD_HEADERS = {
    "user-agent": "Mozilla/5.0 (Windows NT 6.3; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/86.0.4240.193 Safari/537.36",
}


def _extract_fb_links_sync(link: str) -> tuple[str, str, str]:
    try:
        resp = SESSION.get(link, headers=FETCH_HEADERS, timeout=25)
    except Exception as e:
        raise ValueError(f"Failed to fetch page: {e}")

    resolved_url = resp.url.split("?")[0]
    html = resp.text

    video_id = ""
    for seg in resolved_url.split("/"):
        if seg.isdigit():
            video_id = seg
            break
    if not video_id:
        raw_params = resp.url.split("?")
        if len(raw_params) > 1:
            for param in raw_params[1].split("&"):
                if param.startswith("v=") and param[2:].isdigit():
                    video_id = param[2:]
                    break
    if not video_id:
        raise ValueError("Could not find video ID. Is this a valid Facebook video link?")

    try:
        target_video_audio_id = (
            html.split(f'"id":"{video_id}"')[1]
            .split('"dash_prefetch_experimental":[')[1]
            .split("]")[0]
            .strip()
        )
    except IndexError:
        try:
            target_video_audio_id = (
                html.split(f'"video_id":"{video_id}"')[1]
                .split('"dash_prefetch_experimental":[')[1]
                .split("]")[0]
                .strip()
            )
        except IndexError:
            raise ValueError(
                "Could not find DASH stream data.\n"
                "Possible: private / age-restricted / story not supported."
            )

    list_str = f"[{target_video_audio_id}]"
    try:
        sources = json.loads(list_str)
    except json.JSONDecodeError as e:
        raise ValueError(f"Failed to parse stream source list: {e}")

    if len(sources) < 2:
        raise ValueError(f"Expected at least 2 stream sources, got {len(sources)}.")

    try:
        video_link = (
            html.split(f'"representation_id":"{sources[0]}"')[1]
            .split('"base_url":"')[1]
            .split('"')[0]
            .replace("\\", "")
        )
    except IndexError:
        raise ValueError(f"Could not extract video stream for source ID: {sources[0]}")

    try:
        audio_link = (
            html.split(f'"representation_id":"{sources[1]}"')[1]
            .split('"base_url":"')[1]
            .split('"')[0]
            .replace("\\", "")
        )
    except IndexError:
        raise ValueError(f"Could not extract audio stream for source ID: {sources[1]}")

    return video_link, audio_link, video_id


def _download_file_sync(url: str, dest: str, chunk_size: int = 1024 * 1024) -> int:
    """Fast download with large chunks (1 MB). Returns bytes written."""
    resp = SESSION.get(url, headers=DOWNLOAD_HEADERS, stream=True, timeout=90)
    resp.raise_for_status()
    total = int(resp.headers.get("content-length", 0))
    downloaded = 0
    with open(dest, "wb") as f:
        for chunk in resp.iter_content(chunk_size=chunk_size):
            if chunk:
                f.write(chunk)
                downloaded += len(chunk)
    return downloaded


async def download_with_progress_async(
    url: str,
    dest: str,
    status_msg: Message,
    label: str = "Downloading",
) -> bool:
    try:
        loop = asyncio.get_event_loop()
        # Run in executor so we can still update progress roughly
        total_holder = [0]

        def _dl():
            resp = SESSION.get(url, headers=DOWNLOAD_HEADERS, stream=True, timeout=90)
            resp.raise_for_status()
            total = int(resp.headers.get("content-length", 0))
            total_holder[0] = total
            downloaded = 0
            last = [0.0]
            with open(dest, "wb") as f:
                for chunk in resp.iter_content(chunk_size=1024 * 1024):  # 1 MB chunks
                    if chunk:
                        f.write(chunk)
                        downloaded += len(chunk)
                        now = time.time()
                        if now - last[0] >= 1.5 or downloaded == total:
                            last[0] = now
                            bar = progress_bar(downloaded, total)
                            size_str = (
                                f"{human_size(downloaded)} / {human_size(total)}"
                                if total
                                else human_size(downloaded)
                            )
                            asyncio.run_coroutine_threadsafe(
                                safe_edit(
                                    status_msg,
                                    f"📥 **{label}**\n{bar}\n`{size_str}`\n\n— {CREDIT}",
                                    min_interval=0,
                                ),
                                loop,
                            )
            return downloaded

        await loop.run_in_executor(_executor, _dl)
        return True
    except Exception as e:
        await safe_edit(status_msg, f"❌ Download မအောင်မြင်ပါ:\n`{e}`\n\n— {CREDIT}")
        return False


def merge_streams(video_path: str, audio_path: str, out_path: str) -> bool:
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-i", video_path, "-i", audio_path,
        "-c", "copy", "-y", out_path,
    ]
    try:
        subprocess.run(cmd, timeout=300, check=True)
        return True
    except Exception:
        return False


async def handle_facebook(client: Client, message: Message, url: str) -> None:
    status = await message.reply_text(
        f"🔍 **Facebook link detected!**\nStarting...\n\n— {CREDIT}"
    )
    await safe_edit(status, f"🔗 **URL မှ Video ထုတ်ယူနေပါသည်...**\n\n— {CREDIT}")

    try:
        video_url, audio_url, video_id = await asyncio.to_thread(_extract_fb_links_sync, url)
    except ValueError as e:
        await safe_edit(status, f"❌ **ထုတ်ယူရာတွင် မအောင်မြင်ပါ:**\n`{e}`\n\n— {CREDIT}")
        return

    raw_video = os.path.join(OUTPUT_FOLDER, f"{video_id}_v.mp4")
    raw_audio = os.path.join(OUTPUT_FOLDER, f"{video_id}_a.mp4")
    merged = os.path.join(OUTPUT_FOLDER, f"{video_id}.mp4")
    thumb = os.path.join(OUTPUT_FOLDER, f"{video_id}.jpg")

    # Concurrent download of video + audio for speed
    await safe_edit(status, f"📥 **Video + Audio ကို တပြိုင်နက် Download လုပ်နေပါသည်...**\n\n— {CREDIT}")

    loop = asyncio.get_event_loop()
    try:
        v_task = loop.run_in_executor(_executor, _download_file_sync, video_url, raw_video)
        a_task = loop.run_in_executor(_executor, _download_file_sync, audio_url, raw_audio)
        await asyncio.gather(v_task, a_task)
    except Exception as e:
        await safe_edit(status, f"❌ Download မအောင်မြင်ပါ:\n`{e}`\n\n— {CREDIT}")
        for f in (raw_video, raw_audio):
            try:
                os.remove(f)
            except Exception:
                pass
        return

    await safe_edit(status, f"⚙️ **Merging streams with FFmpeg...**\n\n— {CREDIT}")
    ok = await asyncio.to_thread(merge_streams, raw_video, raw_audio, merged)
    for f in (raw_video, raw_audio):
        try:
            os.remove(f)
        except Exception:
            pass
    if not ok:
        await safe_edit(status, f"❌ **Merge failed.**\n\n— {CREDIT}")
        return

    await safe_edit(status, f"🖼️ **Thumbnail ဖန်တီးနေပါသည်...**\n\n— {CREDIT}")
    has_thumb = await asyncio.to_thread(extract_thumbnail, merged, thumb)
    duration, width, height = await asyncio.to_thread(get_video_metadata, merged)

    await safe_edit(status, f"📤 **ပေးပို့ခြင်း စတင်နေပါသည်...**\n\n— {CREDIT}")
    try:
        await client.send_video(
            chat_id=message.chat.id,
            video=merged,
            thumb=thumb if has_thumb else None,
            duration=duration,
            width=width,
            height=height,
            caption=(
                f"✅ **Facebook Video**\n"
                f"🆔 `{video_id}`\n"
                f"⏱ `{duration}s`  📐 `{width}×{height}`\n\n"
                f"— {CREDIT}"
            ),
            supports_streaming=True,
            progress=make_upload_cb(status, loop),
        )
        await status.edit_text(f"✅ **ပေးပို့ခြင်း အောင်မြင်ပါသည်!**\n\n— {CREDIT}")
    except Exception as e:
        await safe_edit(status, f"❌ **ပေးပို့မရပါ:**\n`{e}`\n\n— {CREDIT}")
    finally:
        for f in (merged, thumb):
            try:
                os.remove(f)
            except Exception:
                pass


# ──────────────────────────────────────────────
# YouTube – optimized yt-dlp
# ──────────────────────────────────────────────
def get_base_ydl_opts(use_cookies: bool = True) -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
        "nocheckcertificate": True,
        "socket_timeout": 30,
        "retries": 5,
        "fragment_retries": 5,
        "concurrent_fragment_downloads": 8,  # faster
        "buffersize": 1024 * 1024,
        "http_chunk_size": 10 * 1024 * 1024,
        "format_sort": ["res", "ext:mp4:m4a", "codec:h264:aac", "size"],
        "extractor_args": {
            "youtube": {
                "player_client": ["web", "mweb", "android", "tv"],
            }
        },
        "http_headers": {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
        },
    }
    if shutil.which("node"):
        opts["js_runtimes"] = {"node": None}
        opts["remote_components"] = ["ejs:github"]

    env_cookies = os.environ.get("USE_COOKIES", "1").strip().lower() not in ("0", "false", "no")
    if (
        use_cookies
        and env_cookies
        and os.path.exists(COOKIES_FILE)
        and os.path.getsize(COOKIES_FILE) > 100
    ):
        opts["cookiefile"] = COOKIES_FILE
    return opts


def _run_ydl(ydl_opts: dict, url: str):
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        if info and "entries" in info:
            info = next((e for e in info["entries"] if e is not None), None)
        if not info:
            return None, None
        path = ydl.prepare_filename(info)
        return info, path


def _download_yt_sync(ydl_opts: dict, url: str):
    original_fmt = ydl_opts.get("format", "best")
    fallback_formats = [
        original_fmt,
        "bestvideo*+bestaudio/best/bestvideo+bestaudio/best",
        "best/18/worst",
    ]
    seen = set()
    formats = []
    for f in fallback_formats:
        if f not in seen:
            seen.add(f)
            formats.append(f)

    last_err = None
    for fmt in formats:
        opts = dict(ydl_opts)
        opts["format"] = fmt
        try:
            return _run_ydl(opts, url)
        except Exception as e:
            last_err = e
    # without cookies
    for fmt in formats:
        opts = dict(ydl_opts)
        opts.pop("cookiefile", None)
        opts["format"] = fmt
        try:
            return _run_ydl(opts, url)
        except Exception as e:
            last_err = e
    raise last_err or Exception("Download failed")


def make_progress_hook(status_msg: Message, loop: asyncio.AbstractEventLoop, label: str):
    last = [0.0]

    def hook(d):
        if d.get("status") != "downloading":
            return
        now = time.time()
        if now - last[0] < 2.0:
            return
        last[0] = now
        total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        downloaded = d.get("downloaded_bytes") or 0
        speed = d.get("_speed_str") or "N/A"
        eta = d.get("_eta_str") or "N/A"
        bar = progress_bar(downloaded, total) if total else "██████████"
        text = (
            f"📥 **{label}**\n"
            f"{bar}\n"
            f"`{human_size(downloaded)}"
            + (f" / {human_size(total)}" if total else "")
            + "`\n"
            f"Speed: `{speed}` | ETA: `{eta}`\n\n"
            f"— {CREDIT}"
        )
        asyncio.run_coroutine_threadsafe(
            safe_edit(status_msg, text, min_interval=0), loop
        )

    return hook


async def handle_youtube(client: Client, message: Message, url: str) -> None:
    if yt_dlp is None:
        await message.reply_text("❌ yt-dlp မရှိပါ။ requirements ကို စစ်ဆေးပါ။")
        return

    status = await message.reply_text(
        f"🔍 **YouTube link detected!**\nStarting...\n\n— {CREDIT}"
    )
    loop = asyncio.get_event_loop()
    safe_title = re.sub(r"[^\w\-]", "_", str(int(time.time())))[:40]
    outtmpl = os.path.join(OUTPUT_FOLDER, f"{safe_title}.%(ext)s")

    ydl_opts = get_base_ydl_opts()
    ydl_opts["format"] = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"
    ydl_opts["outtmpl"] = outtmpl
    ydl_opts["merge_output_format"] = "mp4"
    ydl_opts["noplaylist"] = True
    ydl_opts["progress_hooks"] = [
        make_progress_hook(status, loop, "YouTube Downloading...")
    ]

    try:
        await safe_edit(status, f"📥 **YouTube ကို Download လုပ်နေပါသည်...**\n\n— {CREDIT}")
        info, path = await asyncio.wait_for(
            loop.run_in_executor(None, _download_yt_sync, ydl_opts, url),
            timeout=600,
        )
        if not info:
            await safe_edit(status, f"❌ Video အချက်အလက် မရရှိပါ။\n\n— {CREDIT}")
            return

        final_path = path or ""
        if not final_path.endswith(".mp4"):
            base = final_path.rsplit(".", 1)[0]
            if os.path.exists(base + ".mp4"):
                final_path = base + ".mp4"

        if not os.path.exists(final_path):
            for f in os.listdir(OUTPUT_FOLDER):
                if f.startswith(safe_title) and f.endswith(".mp4"):
                    final_path = os.path.join(OUTPUT_FOLDER, f)
                    break

        if not os.path.exists(final_path):
            await safe_edit(status, f"❌ Video ဖိုင် မတွေ့ပါ။\n\n— {CREDIT}")
            return

        title = info.get("title", "Video")
        duration, width, height = await asyncio.to_thread(get_video_metadata, final_path)
        thumb_path = os.path.join(OUTPUT_FOLDER, f"{safe_title}_thumb.jpg")
        has_thumb = await asyncio.to_thread(extract_thumbnail, final_path, thumb_path)

        await safe_edit(status, f"📤 Telegram သို့ ပို့နေပါသည်...\n\n— {CREDIT}")
        await client.send_video(
            chat_id=message.chat.id,
            video=final_path,
            caption=f"✅ **{title}**\n\n— {CREDIT}",
            duration=duration,
            width=width,
            height=height,
            thumb=thumb_path if has_thumb else None,
            supports_streaming=True,
            progress=make_upload_cb(status, loop),
        )
        await status.delete()
    except asyncio.TimeoutError:
        await safe_edit(
            status,
            f"❌ ဒေါင်းလုဒ် အချိန်ကျော်လွန်သွားပါပြီ (10 မိနစ်)။\n\n— {CREDIT}",
        )
    except Exception as e:
        await safe_edit(status, f"❌ အမှား:\n`{str(e)[:300]}`\n\n— {CREDIT}")
    finally:
        for f in os.listdir(OUTPUT_FOLDER):
            if f.startswith(safe_title):
                try:
                    os.remove(os.path.join(OUTPUT_FOLDER, f))
                except Exception:
                    pass


# ──────────────────────────────────────────────
# Pinterest
# ──────────────────────────────────────────────
def is_valid_mp4(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            return b"ftyp" in f.read(64)
    except Exception:
        return False


def _pinterest_ytdlp_sync(url: str, output_path: str) -> tuple[bool, str]:
    ydl_opts = {
        "format": "bv*+ba/b",
        "merge_output_format": "mp4",
        "outtmpl": output_path,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "retries": 3,
        "concurrent_fragment_downloads": 4,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])
        return True, ""
    except Exception as e:
        return False, str(e)[:400]


async def handle_pinterest(client: Client, message: Message, url: str) -> None:
    status = await message.reply_text(
        f"🔍 **Pinterest link detected!**\nစစ်ဆေးနေပါတယ်...\n\n— {CREDIT}"
    )

    try:
        if pinterest is None:
            await safe_edit(status, "❌ pinterest-downloader မရှိပါ။")
            return

        result = await asyncio.to_thread(pinterest.get_pin, url)
        if not result.get("ok"):
            await safe_edit(
                status,
                f"❌ Pin မရပါ\n{result.get('error', {}).get('message', '')}\n\n— {CREDIT}",
            )
            return

        pin = result.get("pin", {})
        media_type = pin.get("media_type", "image")
        title = pin.get("title") or pin.get("description") or ""
        caption = f"📌 {title[:180]}" if title else "📥 Pinterest Media"
        caption += f"\n\n— {CREDIT}"

        with tempfile.TemporaryDirectory() as tmpdir:
            file_path = None

            if media_type == "video":
                await safe_edit(status, f"⬇️ Video ဒေါင်းလုဒ် စတင်နေပါတယ်...\n\n— {CREDIT}")
                output_path = os.path.join(tmpdir, "video.%(ext)s")
                success, err_msg = await asyncio.to_thread(
                    _pinterest_ytdlp_sync, url, output_path
                )
                if success:
                    for f in os.listdir(tmpdir):
                        if f.endswith((".mp4", ".mkv", ".webm")):
                            candidate = os.path.join(tmpdir, f)
                            if os.path.getsize(candidate) > 20000:
                                file_path = candidate
                                break
                if not file_path:
                    try:
                        dl = await asyncio.to_thread(
                            pinterest.download_pin, url, path=tmpdir
                        )
                        if dl.get("ok"):
                            candidate = dl["path"]
                            if is_valid_mp4(candidate) and os.path.getsize(candidate) > 20000:
                                file_path = candidate
                    except Exception:
                        pass
                if not file_path:
                    await safe_edit(
                        status,
                        f"❌ Video မရနိုင်ပါ\n<code>{err_msg or 'Unknown'}</code>\n\n— {CREDIT}",
                    )
                    return
            else:
                await safe_edit(status, f"⬇️ Image ဒေါင်းလုဒ် လုပ်နေပါတယ်...\n\n— {CREDIT}")
                dl = await asyncio.to_thread(pinterest.download_pin, url, path=tmpdir)
                if dl.get("ok"):
                    file_path = dl["path"]
                else:
                    await safe_edit(status, f"❌ Image မရပါ\n\n— {CREDIT}")
                    return

            size = os.path.getsize(file_path)
            if size > 49 * 1024 * 1024:
                await safe_edit(
                    status,
                    f"⚠️ ဖိုင်ကြီးလွန်း ({human_size(size)})\n\n— {CREDIT}",
                )
                return

            await safe_edit(status, f"📤 ပို့နေပါသည်...\n\n— {CREDIT}")
            if media_type == "video" or file_path.endswith((".mp4", ".mkv", ".webm")):
                await client.send_document(
                    message.chat.id,
                    file_path,
                    caption=caption + f"\n📁 {human_size(size)}",
                    file_name="pinterest_video.mp4",
                )
            elif file_path.endswith(".gif"):
                await client.send_animation(
                    message.chat.id, file_path, caption=caption
                )
            else:
                await client.send_photo(message.chat.id, file_path, caption=caption)

        try:
            await status.delete()
        except Exception:
            pass
    except Exception as e:
        await safe_edit(status, f"❌ Error\n`{str(e)[:300]}`\n\n— {CREDIT}")


# ──────────────────────────────────────────────
# TikTok – tikwm API + fast download
# ──────────────────────────────────────────────
def clean_filename(text: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "", text or "")[:80]


def tiktok_api(url: str) -> dict:
    api = "https://tikwm.com/api/"
    payload = {"url": url, "hd": 1}
    r = SESSION.post(api, data=payload, timeout=15)
    return r.json()


def _download_bytes_sync(url: str, timeout: int = 60) -> bytes:
    resp = SESSION.get(url, stream=True, timeout=timeout)
    resp.raise_for_status()
    chunks = []
    for chunk in resp.iter_content(chunk_size=1024 * 256):  # 256 KB
        if chunk:
            chunks.append(chunk)
    return b"".join(chunks)


async def handle_tiktok(client: Client, message: Message, url: str) -> None:
    status = await message.reply_text(f"⏳ Preparing TikTok download...\n\n— {CREDIT}")

    try:
        r = await asyncio.to_thread(tiktok_api, url)
        d = r.get("data")
        if not d:
            await safe_edit(status, f"❌ Download မအောင်မြင်ပါ\n\n— {CREDIT}")
            return

        title = clean_filename(d.get("title", "TikTok"))
        author = clean_filename(d.get("author", {}).get("nickname", "User"))
        images = d.get("images")

        if images:
            total_images = len(images)
            for i, img in enumerate(images, start=1):
                await safe_edit(
                    status,
                    f"📸 Photo {i}/{total_images} download လုပ်နေပါတယ်...\n\n— {CREDIT}",
                )
                data = await asyncio.to_thread(_download_bytes_sync, img, 25)
                bio = io.BytesIO(data)
                bio.name = f"{title}_{i}.jpg"
                await client.send_photo(
                    message.chat.id,
                    photo=bio,
                    caption=f"📸 {title} - {author} ({i})",
                )
            keyboard = InlineKeyboardMarkup(
                [[InlineKeyboardButton("🎵 Download Music MP3", callback_data=f"mp3|{url}")]]
            )
            await client.send_message(
                message.chat.id,
                "🎵 Music လိုရင် အောက်က Button နှိပ်ပါ",
                reply_markup=keyboard,
            )
            await status.delete()
            return

        # Video
        await safe_edit(status, f"⬇️ Video download လုပ်နေပါတယ်...\n\n— {CREDIT}")
        video_url = d.get("play") or d.get("hdplay") or d.get("wmplay")
        if not video_url:
            await safe_edit(status, f"❌ Video URL မရပါ\n\n— {CREDIT}")
            return

        data = await asyncio.to_thread(_download_bytes_sync, video_url, 90)
        bio = io.BytesIO(data)
        bio.name = f"{title} - {author}.mp4"

        await client.send_video(
            message.chat.id,
            video=bio,
            caption=f"🎬 {title} - {author}\n\n— {CREDIT}",
            supports_streaming=True,
        )
        keyboard = InlineKeyboardMarkup(
            [[InlineKeyboardButton("🎵 Download Music MP3", callback_data=f"mp3|{url}")]]
        )
        await client.send_message(
            message.chat.id,
            "🎵 Music လိုရင် အောက်က Button နှိပ်ပါ",
            reply_markup=keyboard,
        )
        await status.delete()
    except Exception as e:
        await safe_edit(status, f"⚠️ TikTok Error\n`{str(e)[:300]}`\n\n— {CREDIT}")


@app.on_callback_query(filters.regex(r"^mp3\|"))
async def mp3_callback(_, query: CallbackQuery):
    url = query.data.split("|", 1)[1]
    await query.answer("MP3 Downloading...")
    wait = await query.message.reply_text(f"⏳ MP3 Downloading...\n\n— {CREDIT}")
    try:
        r = await asyncio.to_thread(tiktok_api, url)
        d = r.get("data")
        if not d or not d.get("music"):
            await safe_edit(wait, f"❌ MP3 မရနိုင်ပါ\n\n— {CREDIT}")
            return
        title = clean_filename(d.get("title", "TikTok"))
        author = clean_filename(d.get("author", {}).get("nickname", "User"))
        data = await asyncio.to_thread(_download_bytes_sync, d["music"], 30)
        bio = io.BytesIO(data)
        bio.name = f"{title} - {author}.mp3"
        await query.message.reply_audio(
            audio=bio,
            caption=f"🎵 {title} - {author}",
            title=title,
            performer=author,
        )
        await wait.delete()
    except Exception as e:
        await safe_edit(wait, f"⚠️ MP3 Error\n`{e}`\n\n— {CREDIT}")


# ──────────────────────────────────────────────
# Main router
# ──────────────────────────────────────────────
@app.on_message(filters.text & ~filters.command(["start", "help"]))
async def router(client: Client, message: Message):
    platform, url = detect_platform(message.text or "")
    if not platform or not url:
        return

    if platform == "facebook":
        await handle_facebook(client, message, url)
    elif platform == "youtube":
        await handle_youtube(client, message, url)
    elif platform == "pinterest":
        await handle_pinterest(client, message, url)
    elif platform == "tiktok":
        await handle_tiktok(client, message, url)


@app.on_message(filters.command("start"))
async def cmd_start(_, message: Message):
    text = (
        "👋 **All-in-One Video Downloader** မှ ကြိုဆိုပါတယ်!\n\n"
        "📥 **Support လုပ်သော platforms:**\n"
        "• Facebook (fb.watch, facebook.com)\n"
        "• YouTube (youtube.com, youtu.be)\n"
        "• Pinterest (pin.it, pinterest.com)\n"
        "• TikTok (tiktok.com) + MP3 button\n\n"
        "⚡ **အင်္ဂါရပ်များ:**\n"
        "• Video + Audio concurrent download (FB ပိုမြန်)\n"
        "• yt-dlp concurrent fragments (YT ပိုမြန်)\n"
        "• HD / watermark-free TikTok\n"
        "• Progress bar နှင့် live status\n"
        "• ၁၀၀% အခမဲ့\n\n"
        f"— {CREDIT}"
    )
    await message.reply_text(text)


@app.on_message(filters.command("help"))
async def cmd_help(_, message: Message):
    await message.reply_text(
        "📖 **အသုံးပြုနည်း:**\n"
        "Facebook / YouTube / Pinterest / TikTok link ကို ပေးပို့ရုံပါ။\n\n"
        "Bot က auto detect လုပ်ပြီး download ပေးပါမည်။\n\n"
        f"— {CREDIT}"
    )


if __name__ == "__main__":
    print(f"🚀 All-in-One Bot starting | {CREDIT}")
    app.run()
