import zipfile
from io import BytesIO
from typing import Annotated

from fastapi import HTTPException, Query, UploadFile
from pydantic import Field

from ..config import MAX_UNZIPPED_BYTES, MAX_UPLOAD_BYTES, MONTHS
from ..db import this_year

# Teks cari/filter dari pengguna: panjang dibatasi (422) supaya ILIKE tidak dipakai membebani database.
TEXT_MAX = 100
Text = Annotated[str, Field(max_length=TEXT_MAX)]
QText = Annotated[str, Query(max_length=TEXT_MAX)]


def check_month(bulan: str) -> None:
    if bulan not in MONTHS:
        raise HTTPException(status_code=422, detail=f"Bulan tidak dikenal: {bulan}")


def read_upload(file: UploadFile, limit: int = MAX_UPLOAD_BYTES) -> bytes:
    """Isi berkas upload; lebih dari limit byte, atau zip (.xlsx/.docx) yang membengkak saat dibuka, ditolak 413."""
    content = file.file.read(limit + 1)
    if len(content) > limit:
        raise HTTPException(status_code=413, detail=f"Berkas lebih dari {limit // 2 ** 20} MB.")
    try:
        unzipped = sum(item.file_size for item in zipfile.ZipFile(BytesIO(content)).infolist())
    except zipfile.BadZipFile:
        return content   # pembaca berkas yang melaporkan "tidak bisa dibaca"
    if unzipped > MAX_UNZIPPED_BYTES:
        raise HTTPException(status_code=413, detail="Isi berkas terlalu besar setelah dibuka.")
    return content


def year(tahun: int | None = None) -> int:
    """Query ?tahun=; default tahun berjalan. Pakai sebagai `tahun: int = Depends(year)`."""
    if tahun is not None and not 2000 <= tahun <= 2100:
        raise HTTPException(status_code=422, detail=f"Tahun tidak dikenal: {tahun}")
    return tahun or this_year()
