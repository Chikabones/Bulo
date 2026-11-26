"""
Точка входа приложения BULO B2B.

Запуск:  uvicorn app.main:app --reload
Документация API:  http://127.0.0.1:8000/docs
"""
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from app.config import BASE_DIR, settings
from app.core.deps import LoginRequired
from app.routers import auth, exports, pages
from app.routers.api import admin as admin_api
from app.routers.api import partner as partner_api
from app.services.errors import ServiceError
from app.core.validation import FIELD_LABELS, humanize_error
from app.templating import templates

app = FastAPI(
    title=settings.app_name,
    description="B2B-платформа заказов выпечки цеха BULO для кофеен-партнёров (Бишкек).",
    version="1.0.0",
)

# Подписанная cookie-сессия: httponly (недоступна JS), SameSite=Lax (защита от CSRF
# при переходах с чужих сайтов). В продакшене за HTTPS включить https_only=True.
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    session_cookie="bulo_session",
    max_age=settings.session_max_age,
    same_site="lax",
    https_only=False,
)

app.mount("/static", StaticFiles(directory=BASE_DIR / "app" / "static"), name="static")

app.include_router(auth.router)
app.include_router(pages.router)
app.include_router(partner_api.router)
app.include_router(admin_api.router)
app.include_router(exports.router)


# ----------------------------- Обработчики ошибок -----------------------------

@app.exception_handler(LoginRequired)
async def login_required_handler(request: Request, _exc: LoginRequired):
    """Неавторизованный пользователь на HTML-странице → на страницу входа."""
    return RedirectResponse("/login", status.HTTP_303_SEE_OTHER)


@app.exception_handler(ServiceError)
async def service_error_handler(request: Request, exc: ServiceError):
    """Нарушение бизнес-правила → JSON с понятным сообщением и нужным HTTP-кодом."""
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
    return templates.TemplateResponse(
        request,
        "error.html",
        {"code": exc.status_code, "message": message},
        status_code=exc.status_code,
    )


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    """Браузеры по умолчанию запрашивают /favicon.ico — отдаём фирменную SVG-иконку."""
    return RedirectResponse("/static/img/favicon.svg", status.HTTP_301_MOVED_PERMANENTLY)


@app.get("/health", include_in_schema=False)
def health() -> dict:
    """Проверка, что сервер жив."""
    return {"status": "ok"}
