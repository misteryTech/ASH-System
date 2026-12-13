import os
import re

from django.core.exceptions import ValidationError

VIDEO_EXTENSIONS = {".mp4", ".webm", ".ogv", ".ogg", ".m4v"}
MAX_VIDEO_BYTES = 300 * 1024 * 1024
_YOUTUBE = re.compile(
    r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|embed/|shorts/|live/)|youtu\.be/)([A-Za-z0-9_-]{11})"
)


def youtube_id(url):
    """The 11-character video id of a YouTube link, or "" if it is not one."""
    match = _YOUTUBE.search(url or "")
    return match.group(1) if match else ""


def validate_video_file(file):
    ext = os.path.splitext(file.name)[1].lower()
    if ext not in VIDEO_EXTENSIONS:
        raise ValidationError(f"Unsupported video type '{ext}'. Use MP4 or WebM.")
    if file.size > MAX_VIDEO_BYTES:
        raise ValidationError("The video is too large. Maximum size is 300 MB.")
