"""
Точка входа приложения BULO B2B.

Запуск:  uvicorn app.main:app --reload
Документация API (только для руководства, после входа):  /docs

Закрытая система: публичных страниц и регистрации нет. Без входа доступны только
страница /login, статика (CSS/JS/иконки) и /health для мониторинга.
"""
from fastapi import Depends, FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from app.config import BASE_DIR, settings
from app.core.deps import LoginRequired, require_management
from app.core.validation import FIELD_LABELS, humanize_error
from app.routers import auth, exports, pages
from app.routers.api import admin as admin_api
from app.routers.api import client as client_api
from app.services.errors import ServiceError
from app.templating import templates

app = FastAPI(
    title=settings.app_name,
    description="Закрытая B2B-система приёма заказов и списаний цеха BULO (Бишкек).",
    version="2.0.0",
    # Стандартные /docs и /openapi.json отключены — ниже они отдаются только руководству
    docs_url=None, redoc_url=None, openapi_url=None,
)

# Подписанная cookie-сессия: httponly (недоступна JS), SameSite=Lax (защита от CSRF
# при переходах с чужих сайтов), Secure — при SESSION_HTTPS_ONLY=true (на сервере с HTTPS).
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    session_cookie="bulo_session",
    max_age=settings.session_max_age,
    same_site="lax",
    https_only=settings.session_https_only,
)

_UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    """
    1) Изменяющие запросы к API принимаются только как JSON. HTML-форма с чужого сайта не может
       отправить application/json без CORS-проверки браузера — это закрывает CSRF.
    2) Защитные заголовки: запрет встраивания во фреймы, MIME-sniffing, утечки Referer.
    """
    if request.method in _UNSAFE and request.url.path.startswith("/api/"):
        ctype = request.headers.get("content-type", "")
        has_body = request.headers.get("content-length", "0") not in ("", "0")
        if has_body and not ctype.startswith("application/json"):
            return JSONResponse(status_code=415, content={"detail": "Ожидается JSON (application/json)"})
    response = await call_next(request)
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if settings.session_https_only:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    return response


app.mount("/static", StaticFiles(directory=BASE_DIR / "app" / "static"), name="static")

app.include_router(auth.router)
app.include_router(pages.router)
app.include_router(client_api.router)
app.include_router(admin_api.router)
app.include_router(exports.router)


# ----------------------------- Документация API (только руководство) -----------------------------

@app.get("/openapi.json", include_in_schema=False)
def openapi_schema(_user=Depends(require_management)):
    return app.openapi()


@app.get("/docs", include_in_schema=False)
def api_docs(_user=Depends(require_management)):
    return get_swagger_ui_html(openapi_url="/openapi.json", title=f"{settings.app_name} — API")


# ----------------------------- Обработчики ошибок -----------------------------

@app.exception_handler(LoginRequired)
async def login_required_handler(request: Request, _exc: LoginRequired):
    """Неавторизованный пользователь на HTML-странице → на страницу входа."""
    return RedirectResponse("/login", status.HTTP_303_SEE_OTHER)


@app.exception_handler(ServiceError)
async def service_error_handler(request: Request, exc: ServiceError):
    """Нарушение бизнес-правила → JSON с понятным сообщением и нужным HTTP-кодом."""
    if not request.url.path.startswith("/api/") and exc.status_code in (403, 404):
        return templates.TemplateResponse(request, "error.html", {"code": exc.status_code, "message": exc.message},
                                          status_code=exc.status_code)
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    """Ошибки валидации — по-русски и в понятном для фронтенда виде (первое сообщение — в toast)."""
    errors = [{"field": ".".join(str(p) for p in e["loc"][1:] if p != "body"), "message": humanize_error(e)}
              for e in exc.errors()]
    if not errors:
        detail = "Некорректные данные"
    else:
        first = errors[0]
        label = FIELD_LABELS.get(first["field"].split(".")[-1], "")
        detail = f"{label}: {first['message']}" if label else first["message"]
    return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        content={"detail": detail, "errors": errors})


_ERROR_TEXTS = {
    403: "Недостаточно прав для этого раздела",
    404: "Такой страницы нет — возможно, её перенесли",
}


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request: Request, exc: StarletteHTTPException):
    """API получает JSON, браузер — брендированную страницу ошибки."""
    if request.url.path.startswith("/api/"):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    message = exc.detail if exc.detail not in (None, "Not Found") else _ERROR_TEXTS.get(exc.status_code, "Ошибка")
    return templates.TemplateResponse(request, "error.html", {"code": exc.status_code, "message": message},
                                      status_code=exc.status_code)


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    """Браузеры по умолчанию запрашивают /favicon.ico — отдаём фирменную SVG-иконку."""
    return RedirectResponse("/static/img/favicon.svg", status.HTTP_301_MOVED_PERMANENTLY)


@app.get("/health", include_in_schema=False)
def health() -> dict:
    """Проверка, что сервер жив (без данных — можно отдавать мониторингу)."""
    return {"status": "ok"}
