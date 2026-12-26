import logging
import psycopg
from contextlib import asynccontextmanager
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import WEB_DIR
from .db import init_db
from .routers import admin, aktivitas, akun, bu, karyawan, monitoring, ppu_pn, rencana, surat
from .templating import render_error


# Jejak login (pantau.auth) masuk ke log service; uvicorn tidak mengatur logger selain miliknya.
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("pantau")

# Skrip hanya dari file sendiri (tanpa skrip inline): semua pustaka di-host sendiri di /shared/vendor. 'unsafe-inline' hanya
# untuk gaya karena komponen UI memakai atribut style. Kebijakan ini juga membatasi ke mana data bisa dikirim.
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="PANTAU API",
    description="PANTAU - monitoring pembayaran iuran",
    version="3.0.0",
    lifespan=lifespan,
    # Dokumentasi otomatis memetakan semua endpoint admin; situs publik tidak memerlukannya.
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.add_middleware(GZipMiddleware, minimum_size=1024)


@app.middleware("http")
async def reject_nul(request: Request, call_next):
    """Byte NUL tidak bisa disimpan PostgreSQL (psycopg melempar galat = 500): ditolak 422 di satu tempat untuk path, query,
    dan body selain multipart (berkas Excel/.docx memang berisi byte 0)."""
    nul = "\x00" in request.scope["path"] or b"%00" in request.scope["query_string"].lower() or b"\x00" in request.scope["query_string"]
    content_type = request.headers.get("content-type", "")
    if not nul and request.method in ("POST", "PUT", "PATCH") and not content_type.startswith("multipart/"):
        body = await request.body()
        nul = b"\x00" in body or b"\\u0000" in body or (content_type.startswith("application/x-www-form-urlencoded") and b"%00" in body.lower())
    if nul:
        return error_response(request, 422, "Teks berisi karakter NUL yang tidak diizinkan.")
    return await call_next(request)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    # Subdomain admin membuka frontend admin, bukan monitoring.
    if (
        request.url.hostname == "admin-pantau.evora-studio.com"
        and request.url.path == "/"
    ):
        return RedirectResponse(url="/admin", status_code=302)

    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = CSP
    # Respons API berisi data pribadi: jangan disimpan di cache browser/proxy. /api/data (ber-ETag) mengatur sendiri.
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    else:
        # Halaman & aset statis: browser wajib cek ulang (304 jika tidak berubah) agar versi baru langsung terpakai.
        response.headers["Cache-Control"] = "no-cache"
    return response

# Pesan bila route tidak memberi pesan sendiri (pesan bawaan FastAPI berbahasa Inggris dan tidak menjelaskan langkah berikutnya).
# Daftar yang sama untuk error dari nginx ada di web/shared/common.js (PANTAU_ERROR_MESSAGES).
ERROR_MESSAGES = {
    400: "Permintaan tidak valid. Muat ulang halaman, lalu coba lagi.",
    401: "Sesi berakhir atau belum masuk. Silakan masuk kembali.",
    403: "Anda tidak punya akses ke halaman ini.",
    404: "Alamat atau data yang dicari tidak ada di PANTAU. Periksa alamatnya, atau kembali ke halaman utama.",
    405: "Halaman ini sudah berubah. Muat ulang halaman; bila tetap muncul, hubungi admin PANTAU.",
    422: "Data yang dikirim tidak lengkap atau formatnya salah. Muat ulang halaman, lalu coba lagi.",
    429: "Terlalu banyak percobaan. Tunggu sebentar, lalu coba lagi.",
    500: "Terjadi kesalahan di server. Coba lagi; bila tetap muncul, hubungi admin PANTAU.",
    503: "Database sedang tidak bisa dihubungi. Coba lagi dalam beberapa detik; bila tetap muncul, hubungi admin PANTAU.",
}
PAGE_TITLES = {404: "Halaman tidak ditemukan", 405: "Halaman tidak ditemukan", 500: "Terjadi kesalahan di server", 503: "Server sedang sibuk"}


def error_response(request: Request, status: int, detail=None, headers=None):
    """API: JSON {"detail": pesan}. Halaman yang dibuka browser: halaman error PANTAU, bukan teks JSON."""
    if not detail or detail == HTTPStatus(status).phrase:
        detail = ERROR_MESSAGES.get(status, ERROR_MESSAGES[500 if status >= 500 else 400])
    headers = {**(headers or {}), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    if request.method == "GET" and not request.url.path.startswith("/api/"):
        title = PAGE_TITLES.get(status, "Terjadi kesalahan")
        return HTMLResponse(render_error(WEB_DIR, status, title, detail if isinstance(detail, str) else ERROR_MESSAGES[422]), status, headers)
    return JSONResponse({"detail": detail}, status, headers)


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    return error_response(request, exc.status_code, exc.detail, exc.headers)


def _field_message(error: dict) -> str:
    """Pesan Indonesia dari jenis galat pydantic. Hanya batas dari aturan model yang dipakai, tidak pernah "input" kiriman."""
    kind, ctx = error["type"], error.get("ctx") or {}
    if kind == "missing":
        return "Wajib diisi."
    if kind == "string_too_long":
        return f"Terlalu panjang, maksimal {ctx.get('max_length')} karakter."
    if kind == "string_too_short":
        return f"Terlalu pendek, minimal {ctx.get('min_length')} karakter."
    if kind == "too_long":
        return f"Terlalu banyak, maksimal {ctx.get('max_length')}."
    if kind == "too_short":
        return f"Terlalu sedikit, minimal {ctx.get('min_length')}."
    if kind in ("greater_than_equal", "greater_than"):
        return f"Minimal {ctx.get('ge', ctx.get('gt'))}."
    if kind in ("less_than_equal", "less_than"):
        return f"Maksimal {ctx.get('le', ctx.get('lt'))}."
    if kind.startswith(("int_", "float_", "decimal_")):
        return "Harus berupa angka."
    if kind.startswith(("date_", "datetime_", "time_")):
        return "Tanggal atau jam tidak valid."
    if kind in ("literal_error", "enum"):
        return "Pilihan tidak valid."
    if kind == "string_type":
        return "Harus berupa teks."
    if kind.startswith("bool_"):
        return "Harus ya atau tidak."
    if kind in ("json_invalid", "model_attributes_type", "dict_type", "list_type"):
        return "Isi permintaan tidak valid."
    return "Isian tidak valid."


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # Hanya lokasi dan jenis galat: "input" berisi isi permintaan (kata sandi, data peserta) dan tidak boleh masuk log atau respons.
    log.info("Permintaan tidak valid %s: %s", request.url.path, [(error["loc"], error["type"]) for error in exc.errors()])
    return error_response(request, 422, [{"loc": [part if isinstance(part, int) else str(part)[:50] for part in error["loc"]], "msg": _field_message(error)}
                                          for error in exc.errors()[:50]])


@app.exception_handler(psycopg.errors.NumericValueOutOfRange)
async def number_out_of_range(request: Request, exc: psycopg.errors.NumericValueOutOfRange):
    return error_response(request, 422, "Angka terlalu besar.")


@app.exception_handler(psycopg.OperationalError)
async def database_unavailable(request: Request, exc: psycopg.OperationalError):
    log.exception("Database PostgreSQL tidak tersedia di %s", request.url.path)
    return error_response(request, 503, headers={"Retry-After": "5"})


@app.exception_handler(psycopg.Error)
async def database_error(request: Request, exc: psycopg.Error):
    log.exception("Kesalahan database di %s", request.url.path)
    return error_response(request, 500)


@app.exception_handler(Exception)
async def server_error(request: Request, exc: Exception):
    # Traceback tetap tercatat oleh uvicorn; pengguna hanya melihat pesan yang bisa ditindaklanjuti.
    return error_response(request, 500)


for route in (monitoring.router, akun.auth, akun.users, admin.router, admin.api, karyawan.api, ppu_pn.api, bu.api, aktivitas.api, rencana.api, surat.api, surat.admin):
    app.include_router(route)

app.mount("/assets", StaticFiles(directory=WEB_DIR / "monitoring" / "assets"), name="monitoring-assets")
app.mount("/admin/assets", StaticFiles(directory=WEB_DIR / "admin" / "assets"), name="admin-assets")
app.mount("/shared", StaticFiles(directory=WEB_DIR / "shared"), name="shared")
