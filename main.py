import io
import math
import os
import random
import struct
import sys
import time
import threading
import wave
import customtkinter
import yt_dlp
from yt_dlp.utils import DownloadCancelled

try:
    import winsound
except ImportError:  # not on Windows
    winsound = None

# ----------------------- PATHS -----------------------

IS_FROZEN = getattr(sys, 'frozen', False)

if IS_FROZEN:
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

SONGS_DIR = os.path.join(BASE_DIR, "Songs")
ERROR_LOG = os.path.join(SONGS_DIR, "errors.log")

# YouTube blocks clients that download too fast: random pause between videos (seconds)
MIN_WAIT = 8
MAX_WAIT = 15

# If YouTube blocks us anyway, wait this long before each new try (seconds)
BLOCK_WAITS = (120, 300)


def find_tools():
    """Returns the paths of ffmpeg and deno (bundled inside the .exe, or installed by pip)."""
    if IS_FROZEN:
        return os.path.join(sys._MEIPASS, "ffmpeg.exe"), os.path.join(sys._MEIPASS, "deno.exe")

    import deno
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe(), deno.find_deno_bin()


# ----------------------- CONTROL FLAGS -----------------------
is_paused = False
is_stopped = False


# ----------------------- FUNCTIONALITY -----------------------

class QuietLogger:
    """The .exe has no console, so yt-dlp must not print anything."""

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        pass

    def error(self, msg):
        pass


def download():
    global is_paused, is_stopped

    playlist_link = text_box.get(1.0, "end-1c").strip()
    if not playlist_link:
        status_message.configure(text="Error: Enter playlist link!", text_color="#FF3B3B")
        return

    selected_mode = format_var.get()
    if not selected_mode:
        status_message.configure(text="Error: Select a download format (MP3 or MP4)!", text_color="#FF3B3B")
        return

    status_message.configure(text_color="#e6e6e6")
    is_paused = False
    is_stopped = False
    
    target_text = selected_mode.split()[0] 
    status_message.configure(text=f"Starting {target_text} download...")
    progressbar.set(0)

    progressbar.place(relx=0.5, rely=0.75, anchor="center")
    download_button.place_forget()
    pause_button.place(relx=0.22, rely=0.88, anchor="center")
    stop_button.place(relx=0.78, rely=0.88, anchor="center")
    resume_button.place_forget()

    threading.Thread(target=download_playlist, args=(playlist_link, selected_mode), daemon=True).start()


def wait_if_paused():
    """Blocks while paused and cancels the download if Stop was pressed."""
    if is_paused and not is_stopped:
        safe_output("Paused…")
    while is_paused and not is_stopped:
        time.sleep(0.2)
    if is_stopped:
        raise DownloadCancelled()


def countdown(seconds, message):
    """Shows a countdown in the status bar. Pause and Stop work during it."""
    for left in range(seconds, 0, -1):
        for _ in range(5):
            wait_if_paused()
            safe_output(f"{message} {left // 60}:{left % 60:02d}")
            time.sleep(0.2)


def base_options():
    ffmpeg_path, deno_path = find_tools()
    return {
        "logger": QuietLogger(),
        "noprogress": True,
        "ffmpeg_location": ffmpeg_path,
        # YouTube needs a JavaScript runtime to hand out working download links
        "js_runtimes": {"deno": {"path": deno_path}},
    }


def format_options(target_format):
    if target_format == "mp3":
        return {
            "format": "bestaudio/best",
            "final_ext": "mp3",
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }],
        }
    return {
        # H.264 + AAC first, because it plays everywhere
        "format": "bv*[vcodec^=avc1]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b",
        "merge_output_format": "mp4",
        "final_ext": "mp4",
        "postprocessors": [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}],
    }


def clean_error(error):
    return str(error).replace("ERROR: ", "").strip().split("\n")[0]


def is_bot_check(error):
    return "not a bot" in str(error)


def with_retries(action):
    """Runs action, and if YouTube blocks us, waits and tries again."""
    for wait in BLOCK_WAITS:
        try:
            return action()
        except Exception as e:
            if not is_bot_check(e):
                raise
        countdown(wait, "YouTube is limiting us, retrying in")
        safe_output("Trying again...")
    return action()


def short_error(error):
    """Error text that fits in the status bar. The full one goes in errors.log."""
    if is_bot_check(error):
        return "YouTube blocked your connection. Try again later."
    return f"Error: {clean_error(error)[:55]}"


def write_error_log(lines):
    try:
        with open(ERROR_LOG, "w", encoding="utf-8") as log:
            log.write("\n".join(lines) + "\n")
    except OSError:
        pass


BOT_CHECK_HELP = (
    "\nYouTube temporarily blocked this internet connection (bot check).\n"
    "Turn off any VPN and try again in a few hours. Videos that are already\n"
    "in the Songs folder are skipped, so the download continues where it stopped."
)


def download_playlist(playlist_link, mode):
    target_format = "mp3" if "MP3" in mode else "mp4"
    current = {"index": 0, "total": 1, "title": ""}

    def on_progress(d):
        wait_if_paused()
        position = f"[{current['index'] + 1}/{current['total']}]"
        if d["status"] == "downloading":
            size = d.get("total_bytes") or d.get("total_bytes_estimate")
            if size:
                done = min(d["downloaded_bytes"] / size, 1)
                update_progress((current["index"] + done) / current["total"])
            safe_output(f"{position} {current['title'][:40]}")
        elif d["status"] == "finished":
            safe_output(f"{position} Converting {current['title'][:32]}")

    try:
        os.makedirs(SONGS_DIR, exist_ok=True)
        if os.path.exists(ERROR_LOG):
            os.remove(ERROR_LOG)
        safe_output("Reading playlist...")

        # One session for the whole playlist, so YouTube gets fewer requests
        ydl = yt_dlp.YoutubeDL({
            **base_options(),
            **format_options(target_format),
            "extract_flat": "in_playlist",
            "progress_hooks": [on_progress],
        })
        info = with_retries(lambda: ydl.extract_info(playlist_link, download=False))

        # A link to a single video has no "entries"
        videos = [v for v in info.get("entries", [info]) if v]
        if not videos:
            raise ValueError("playlist is empty or private")
    except DownloadCancelled:
        reset_ui_after_stop()
        return
    except Exception as e:
        write_error_log([clean_error(e)] + ([BOT_CHECK_HELP] if is_bot_check(e) else []))
        safe_output(short_error(e), is_error=True)
        finish_ui()
        return

    with ydl:
        download_videos(ydl, videos, target_format, current)


def download_videos(ydl, videos, target_format, current):
    total = len(videos)
    current["total"] = total
    failed = []
    used_titles = set()
    must_wait = False

    for index, video in enumerate(videos):
        title = video.get("title") or video["id"]
        current.update(index=index, title=title)

        # Two different videos can share a title: keep both files
        name_template = "%(title).150B.%(ext)s"
        if title in used_titles:
            name_template = "%(title).150B [%(id)s].%(ext)s"
        used_titles.add(title)
        ydl.params["outtmpl"]["default"] = os.path.join(SONGS_DIR.replace("%", "%%"), name_template)

        try:
            wait_if_paused()
            file_path = ydl.prepare_filename({"id": video["id"], "title": title, "ext": target_format})
            if os.path.exists(file_path):
                update_progress((index + 1) / total)
                continue

            if must_wait:
                countdown(random.randint(MIN_WAIT, MAX_WAIT), f"[{index + 1}/{total}] Next video in")
            must_wait = True
            safe_output(f"[{index + 1}/{total}] {title[:40]}")
            url = f"https://www.youtube.com/watch?v={video['id']}"
            with_retries(lambda: ydl.download([url]))
        except DownloadCancelled:
            reset_ui_after_stop()
            return
        except Exception as e:
            failed.append(f"{title} ({video['id']}): {clean_error(e)}")
            if is_bot_check(e):
                # The rest would fail too, and more requests only make the block last longer
                write_error_log(failed + [BOT_CHECK_HELP])
                safe_output(short_error(e), is_error=True)
                finish_ui()
                return

        update_progress((index + 1) / total)

    if failed:
        write_error_log(failed)
        safe_output(f"{total - len(failed)}/{total} downloaded. See Songs/errors.log", is_error=True)
    else:
        safe_output(f"Ready ✓ {total}/{total} downloaded!")
    finish_ui()
    play_done_sound()


def make_chime():
    """Builds a short three-note sound (C, E, G), so the app needs no sound file."""
    rate = 44100
    samples = []
    for note, length in ((523, 0.15), (659, 0.15), (784, 0.5)):
        count = int(rate * length)
        for i in range(count):
            volume = min(i / 200, 1) * (1 - i / count)
            samples.append(int(12000 * volume * math.sin(2 * math.pi * note * i / rate)))

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(rate)
        sound.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return buffer.getvalue()


def play_done_sound():
    if winsound is None:
        return
    try:
        winsound.PlaySound(make_chime(), winsound.SND_MEMORY)
    except RuntimeError:
        pass  # no audio device


def reset_ui_after_stop():
    safe_output("Stopped by user.")
    finish_ui()


def finish_ui():
    root.after(0, lambda: _restore_buttons())


def _restore_buttons():
    progressbar.place_forget()
    pause_button.place_forget()
    resume_button.place_forget()
    stop_button.place_forget()
    download_button.place(relx=0.5, rely=0.78, anchor="center")


def safe_output(message, is_error=False):
    color = "#FF3B3B" if is_error else "#e6e6e6"
    root.after(0, lambda: status_message.configure(text=message, text_color=color))


def update_progress(value):
    root.after(0, lambda: progressbar.set(value))


# ----------------------- PAUSE / RESUME / STOP -----------------------

def pause_download():
    global is_paused
    is_paused = True
    pause_button.place_forget()
    resume_button.place(relx=0.22, rely=0.88, anchor="center")


def resume_download():
    global is_paused
    is_paused = False
    safe_output("Resuming…")
    resume_button.place_forget()
    pause_button.place(relx=0.22, rely=0.88, anchor="center")


def stop_download():
    global is_stopped
    is_stopped = True
    safe_output("Stopping…")


# ----------------------- UI CONFIGURATION -----------------------

customtkinter.set_appearance_mode("dark")

root = customtkinter.CTk()
root.title("Play.listed Downloader")
root.geometry("700x600")
root.resizable(False, False)
root.configure(bg="#121212") 


# ----------------------- HEADER -----------------------

title_frame = customtkinter.CTkFrame(
    root,
    fg_color="transparent",
    width=700,
    height=80
)
title_frame.place(relx=0.5, rely=0.10, anchor="center")

title = customtkinter.CTkLabel(
    title_frame,
    text="Play.listed",
    font=("Segoe UI", 46, "bold"),
    text_color="white",
    fg_color="transparent"
)
title.pack()

subtitle = customtkinter.CTkLabel(
    title_frame,
    text="© Adelin Prelipcean — YouTube Playlist Downloader",
    font=("Segoe UI", 16),
    text_color="#bbbbbb",
    fg_color="transparent"
)
subtitle.pack()


# ----------------------- MAIN CARD -----------------------

card = customtkinter.CTkFrame(
    root,
    width=550,
    height=400,
    corner_radius=12,
    fg_color="#1E1E1E"
)
card.place(relx=0.5, rely=0.55, anchor="center")

# Label
label2 = customtkinter.CTkLabel(
    card,
    text="Insert your playlist link:",
    font=("Segoe UI", 17),
    text_color="white"
)
label2.place(relx=0.5, rely=0.12, anchor="center")

# Textbox
text_box = customtkinter.CTkTextbox(
    card,
    width=480,
    height=40,
    corner_radius=8,
    fg_color="#0F0F0F",
    text_color="white",
    border_color="#FF3B3B",
    border_width=2,
    font=("Segoe UI", 15)
)
text_box.place(relx=0.5, rely=0.28, anchor="center")

# Format Selector
format_var = customtkinter.StringVar(value="") 

format_switch = customtkinter.CTkSegmentedButton(
    card,
    values=["MP3 (Audio)", "MP4 (Video)"],
    variable=format_var,
    width=200,
    height=30,
    corner_radius=15,
    selected_color="#FF3B3B",
    selected_hover_color="#CC2E2E",
    unselected_color="#333333",
    unselected_hover_color="#444444",
    font=("Segoe UI Semibold", 14)
)
format_switch.place(relx=0.5, rely=0.48, anchor="center")

# Status Message
status_message = customtkinter.CTkLabel(
    card,
    text="Waiting for playlist link...",
    width=480,
    height=35,
    corner_radius=8,
    fg_color="#181818",
    text_color="#e6e6e6",
    font=("Segoe UI", 15),
    anchor="w",
    padx=12
)
status_message.place(relx=0.5, rely=0.62, anchor="center")

# Progress Bar
progressbar = customtkinter.CTkProgressBar(
    card,
    width=480,
    height=15,
    corner_radius=5,
    progress_color="#FF3B3B",
    fg_color="#2a2a2a"
)
progressbar.set(0)
progressbar.place_forget()


# ----------------------- CONTROLS -----------------------

download_button = customtkinter.CTkButton(
    card,
    text="Download",
    width=300,
    height=50,
    corner_radius=25,
    fg_color="#FF3B3B",
    hover_color="#CC2E2E",
    font=("Segoe UI Semibold", 20),
    command=download
)
download_button.place(relx=0.5, rely=0.78, anchor="center")


pause_button = customtkinter.CTkButton(
    card,
    text="Pause",
    width=150,
    height=40,
    corner_radius=20,
    fg_color="#444444",
    hover_color="#333333",
    font=("Segoe UI Semibold", 16),
    command=pause_download
)
pause_button.place_forget()

resume_button = customtkinter.CTkButton(
    card,
    text="Resume",
    width=150,
    height=40,
    corner_radius=20,
    fg_color="#1F8BFF",
    hover_color="#166FCC",
    font=("Segoe UI Semibold", 16),
    command=resume_download
)
resume_button.place_forget()

stop_button = customtkinter.CTkButton(
    card,
    text="Stop",
    width=150,
    height=40,
    corner_radius=20,
    fg_color="#FF3B3B",
    hover_color="#CC2E2E",
    font=("Segoe UI Semibold", 16),
    command=stop_download
)
stop_button.place_forget()


root.mainloop()
