"""Медиа: загрузка фото/видео, галереи, привязка к позициям, удаление."""
from __future__ import annotations

import logging
import re

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.deps import Principal, check_csrf, need_edit, page_principal, redirect
from app.backend.ui import page
from app.config import settings
from app.database.session import get_session
from app.models.entities import Company, Item, MediaFile
from app.services.plans import PlanLimitError, ensure_feature, ensure_storage
from app.services.uploads import UploadError, check_upload

log = logging.getLogger(__name__)
router = APIRouter(prefix="/app/media", tags=["panel"])
MIME = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp", "mp4": "video/mp4", "webm": "video/webm"}


def _path(m: MediaFile):
    return settings.media_dir / str(m.company_id) / m.stored_name


async def _used_bytes(session: AsyncSession, company_id: int) -> int:
    q = select(func.coalesce(func.sum(MediaFile.size), 0)).where(MediaFile.company_id == company_id)
    return int((await session.execute(q)).scalar_one())


async def _item_for(session, company_id: int, item_id: int, kind: str):
    """Проверяет привязку: видео — только к услугам; позиция должна принадлежать компании."""
    item = (await session.execute(select(Item).where(Item.id == item_id, Item.company_id == company_id))).scalar_one_or_none()
    if not item:
        raise UploadError("Позиция для привязки не найдена")
    if kind == "video" and item.kind != "service":
        raise UploadError("Видео можно привязать только к услуге")
    return item


@router.get("")
async def media_page(request: Request, p: Principal = Depends(page_principal), session: AsyncSession = Depends(get_session)):
    files = list((await session.execute(select(MediaFile).where(MediaFile.company_id == p.company_id)
                                        .order_by(MediaFile.id.desc()))).scalars())
    items = list((await session.execute(select(Item).where(Item.company_id == p.company_id).order_by(Item.title))).scalars())
    names = {i.id: i.title for i in items}
    galleries = sorted({m.gallery for m in files if m.gallery})
    used = await _used_bytes(session, p.company_id)
    return await page(request, session, p, "media.html", "/app/media", files=files, items=items, names=names,
                      galleries=galleries, used=used, max_image=settings.max_image_mb, max_video=settings.max_video_mb)


@router.get("/file/{media_id}")
async def media_file(media_id: int, p: Principal = Depends(page_principal), session: AsyncSession = Depends(get_session)):
    """Отдаёт файл только сотруднику той же компании."""
    m = (await session.execute(select(MediaFile).where(MediaFile.id == media_id, MediaFile.company_id == p.company_id))).scalar_one_or_none()
    path = _path(m) if m else None
    if not m or not path.is_file():
        raise HTTPException(404, "Файл не найден")
    ext = m.stored_name.rsplit(".", 1)[-1]
    return FileResponse(path, media_type=MIME.get(ext, "application/octet-stream"),
                        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"})


@router.post("/upload")
async def media_upload(request: Request, csrf: str = Form(""), gallery: str = Form(""), item_id: int = Form(0),
                       files: list[UploadFile] = File(...), p: Principal = Depends(page_principal),
                       session: AsyncSession = Depends(get_session)):
    check_csrf(request, csrf)
    need_edit(p)
    company = await session.get(Company, p.company_id)
    gallery = re.sub(r"\s+", " ", gallery).strip()[:80]
    if gallery:
        try:
            ensure_feature(company.plan, "gallery")
        except PlanLimitError as e:
            return redirect("/app/media", err=f"{e}. Перейдите на тариф BUSINESS или PRO.")
    limit = max(settings.max_image_mb, settings.max_video_mb) * 1024 * 1024
    used = await _used_bytes(session, p.company_id)
    saved, errors = 0, []
    folder = settings.media_dir / str(p.company_id)
    folder.mkdir(parents=True, exist_ok=True)
    for f in files:
        name = (f.filename or "файл")[:60]
        if not f.filename:
            continue
        try:
            data = await f.read(limit + 1)  # читаем не больше лимита + 1 байт
            checked = check_upload(data[:16], len(data))
            if checked.kind == "video":
                ensure_feature(company.plan, "video")
            ensure_storage(company.plan, used, checked.size)
            if item_id:
                await _item_for(session, p.company_id, item_id, checked.kind)
            if gallery and checked.kind != "image":
                raise UploadError("В галерею можно добавлять только фотографии")
        except (UploadError, PlanLimitError) as e:
            errors.append(f"{name}: {e}")
            continue
        (folder / checked.stored_name).write_bytes(data)
        session.add(MediaFile(company_id=p.company_id, kind=checked.kind, stored_name=checked.stored_name,
                              original_name=name, size=checked.size, gallery=gallery or None, item_id=item_id or None))
        used += checked.size
        saved += 1
    await session.commit()
    msg = f"Загружено файлов: {saved}" if saved else None
    return redirect("/app/media", msg=msg, err="; ".join(errors)[:600] or None)


@router.post("/{media_id}/update")
async def media_update(media_id: int, request: Request, csrf: str = Form(""), gallery: str = Form(""), item_id: int = Form(0),
                       p: Principal = Depends(page_principal), session: AsyncSession = Depends(get_session)):
    check_csrf(request, csrf)
    need_edit(p)
    m = (await session.execute(select(MediaFile).where(MediaFile.id == media_id, MediaFile.company_id == p.company_id))).scalar_one_or_none()
    if not m:
        raise HTTPException(404, "Файл не найден")
    company = await session.get(Company, p.company_id)
    gallery = re.sub(r"\s+", " ", gallery).strip()[:80]
    try:
        if gallery:
            ensure_feature(company.plan, "gallery")
            if m.kind != "image":
                raise UploadError("В галерею можно добавлять только фотографии")
        if item_id:
            await _item_for(session, p.company_id, item_id, m.kind)
    except (UploadError, PlanLimitError) as e:
        return redirect("/app/media", err=str(e))
    m.gallery, m.item_id = gallery or None, item_id or None
    await session.commit()
    return redirect("/app/media", msg="Сохранено")


@router.post("/{media_id}/delete")
async def media_delete(media_id: int, request: Request, csrf: str = Form(""), p: Principal = Depends(page_principal),
                       session: AsyncSession = Depends(get_session)):
    check_csrf(request, csrf)
    need_edit(p)
    m = (await session.execute(select(MediaFile).where(MediaFile.id == media_id, MediaFile.company_id == p.company_id))).scalar_one_or_none()
    if not m:
        raise HTTPException(404, "Файл не найден")
    try:
        _path(m).unlink(missing_ok=True)
    except OSError:
        log.exception("Не удалось удалить файл %s", m.stored_name)
    await session.delete(m)
    await session.commit()
    return redirect("/app/media", msg="Файл удалён")
