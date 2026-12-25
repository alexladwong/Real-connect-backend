"""Photo upload processing: validation, EXIF stripping, safe re-encoding."""
import io
import logging
from urllib.parse import urlparse

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile, UploadedFile
from PIL import Image, UnidentifiedImageError
from rest_framework.exceptions import ValidationError

logger = logging.getLogger(__name__)

ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
MAX_FILE_SIZE = 8 * 1024 * 1024  # 8 MB
MAX_DIMENSION = 4000
TARGET_MAX_DIMENSION = 1600
MAX_PHOTOS_PER_PROFILE = 6


class PhotoValidationError(ValidationError):
    pass


def validate_and_clean_photo(upload: UploadedFile) -> tuple[bytes, str]:
    """Validate an uploaded image and return (clean_bytes, extension).

    Strips all metadata (including EXIF/GPS) by re-encoding the pixel data.
    """
    if upload.size > MAX_FILE_SIZE:
        raise PhotoValidationError({"image": "File exceeds the 8 MB limit."})

    try:
        img = Image.open(upload)
        img.verify()
    except (UnidentifiedImageError, OSError):
        raise PhotoValidationError({"image": "Uploaded file is not a valid image."})

    upload.seek(0)
    try:
        img = Image.open(upload)
        img.load()
    except (UnidentifiedImageError, OSError):
        raise PhotoValidationError({"image": "Uploaded file is not a valid image."})

    if img.format not in ALLOWED_FORMATS:
        raise PhotoValidationError({"image": "Only JPEG, PNG and WebP images are allowed."})
    if max(img.size) > MAX_DIMENSION:
        raise PhotoValidationError({"image": "Image dimensions exceed the maximum allowed."})

    # Strip metadata by re-encoding pixels only.
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
    if max(img.size) > TARGET_MAX_DIMENSION:
        img.thumbnail((TARGET_MAX_DIMENSION, TARGET_MAX_DIMENSION), Image.LANCZOS)

    buf = io.BytesIO()
    out_format = {"JPEG": "JPEG", "PNG": "PNG", "WEBP": "WEBP"}[img.format]
    save_kwargs = {"quality": 88} if out_format in ("JPEG", "WEBP") else {}
    img.save(buf, format=out_format, **save_kwargs)
    ext = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}[img.format]
    return buf.getvalue(), ext


DEFAULT_REMOTE_HOSTS = ("ufs.sh", "utfs.io")
REMOTE_DOWNLOAD_LIMIT = MAX_FILE_SIZE + 1024 * 1024  # small headroom over the cap


def _remote_host_allowed(hostname: str) -> bool:
    allowed = getattr(settings, "PHOTO_REMOTE_ALLOWED_HOSTS", DEFAULT_REMOTE_HOSTS)
    host = hostname.lower()
    return any(host == suffix.lstrip(".") or host.endswith("." + suffix.lstrip(".")) for suffix in allowed)


def fetch_remote_photo(url: str) -> UploadedFile:
    """Download an image from an allowlisted host (e.g. the UploadThing CDN).

    The result still goes through validate_and_clean_photo, so EXIF/GPS
    stripping and format checks apply identically to direct uploads.
    """
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname or not _remote_host_allowed(parsed.hostname):
        raise PhotoValidationError({"image_url": "Image URL is not from an allowed host."})

    import httpx

    try:
        with httpx.stream("GET", url, timeout=15, follow_redirects=False) as resp:
            if resp.status_code != 200:
                raise PhotoValidationError({"image_url": "Could not fetch the image."})
            declared = int(resp.headers.get("content-length") or 0)
            if declared > REMOTE_DOWNLOAD_LIMIT:
                raise PhotoValidationError({"image": "File exceeds the 8 MB limit."})
            chunks = []
            size = 0
            for chunk in resp.iter_bytes(64 * 1024):
                size += len(chunk)
                if size > REMOTE_DOWNLOAD_LIMIT:
                    raise PhotoValidationError({"image": "File exceeds the 8 MB limit."})
                chunks.append(chunk)
    except httpx.HTTPError:
        raise PhotoValidationError({"image_url": "Could not fetch the image."})

    content_type = resp.headers.get("content-type", "").split(";")[0].strip()
    data = b"".join(chunks)
    name = parsed.path.rsplit("/", 1)[-1] or "photo"
    return SimpleUploadedFile(name, data, content_type=content_type or "application/octet-stream")


def create_photo_renditions(image_bytes: bytes) -> tuple[bytes, bytes]:
    """Return 640px card and 1600px profile WebP renditions."""
    try:
        source = Image.open(io.BytesIO(image_bytes))
        source.load()
    except (UnidentifiedImageError, OSError):
        raise PhotoValidationError({"image": "Stored photo could not be decoded."})

    source = source.convert("RGBA" if "A" in source.getbands() else "RGB")

    def render(max_dimension: int) -> bytes:
        image = source.copy()
        image.thumbnail((max_dimension, max_dimension), Image.Resampling.LANCZOS)
        output = io.BytesIO()
        image.save(output, format="WEBP", quality=86, method=6)
        return output.getvalue()

    return render(640), render(1600)
