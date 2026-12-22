"""The media a model can read and the extensions used for files in a run's record."""

import re

BINARY = "application/octet-stream"
PDF = "application/pdf"
MAX_MEDIA_BYTES = 5 * 1024 * 1024
MAX_IMAGE_SIDE = 2048

# MIME type to Pillow format and the extension stored.
IMAGES = {"image/png": ("PNG", "png"), "image/jpeg": ("JPEG", "jpg"), "image/webp": ("WEBP", "webp")}
MEDIA_TYPES = {mime: extension for mime, (_, extension) in IMAGES.items()} | {PDF: "pdf"}
IMAGE_MIME = {decoder: mime for mime, (decoder, _) in IMAGES.items()}
# Other attachments keep their extension when it fits.
EXTENSION = re.compile(r"\.([A-Za-z0-9]{1,10})$")
