from fastapi import HTTPException

from ..config import MONTHS
from ..db import this_year


def check_month(bulan: str) -> None:
    if bulan not in MONTHS:
        raise HTTPException(status_code=422, detail=f"Bulan tidak dikenal: {bulan}")


def year(tahun: int | None = None) -> int:
    """Query ?tahun=; default tahun berjalan. Pakai sebagai `tahun: int = Depends(year)`."""
    if tahun is not None and not 2000 <= tahun <= 2100:
        raise HTTPException(status_code=422, detail=f"Tahun tidak dikenal: {tahun}")
    return tahun or this_year()
