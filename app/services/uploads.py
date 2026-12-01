"""Проверка загружаемых файлов: расширение, размер и реальный формат по сигнатуре."""
from __future__ import annotations

import secrets
from dataclasses import dataclass

from app.config import settings


class UploadError(ValueError):
    pass


# сигнатуры (magic bytes) -> (kind, ext)
_SIGNATURES = [
    (b"\xff\xd8\xff", "image", "jpg"),
    (b"\x89PNG\r\n\x1a\n", "image", "png"),
    (b"RIFF", "image", "webp"),  # дополнительно проверяется WEBP ниже
]


@dataclass(frozen=True)
class CheckedUpload:
    kind: str  # image | video
    ext: str
    size: int
    stored_name: str  # случайное имя, исходное имя пользователя на диск не попадает


def _sniff(head: bytes) -> tuple[str, str] | None:
    for sig, kind, ext in _SIGNATURES:
        if head.startswith(sig):
            if ext == "webp" and head[8:12] != b"WEBP":
                continue
            return kind, ext
    if head[4:8] == b"ftyp":  # mp4/mov
        return "video", "mp4"
    if head.startswith(b"\x1aE\xdf\xa3"):
        return "video", "webm"
    return None


def check_upload(head: bytes, size: int) -> CheckedUpload:
    found = _sniff(head)
    if not found:
        raise UploadError("Неподдерживаемый формат. Разрешены JPG, PNG, WEBP, MP4, WEBM")
    kind, ext = found
    limit_mb = settings.max_image_mb if kind == "image" else settings.max_video_mb
    if size <= 0:
        raise UploadError("Пустой файл")
    if size > limit_mb * 1024 * 1024:
        raise UploadError(f"Файл больше {limit_mb} МБ")
    return CheckedUpload(kind, ext, size, f"{secrets.token_hex(16)}.{ext}")
