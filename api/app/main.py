import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .routes import auth, events, guest
from .services import storage

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
# Selfies arrive as JSON bodies held in memory; never log request bodies. Access logs carry path + status only.


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        storage.ensure_bucket()
    except Exception as e:  # storage may still be starting; uploads will fail loudly if it stays down
        logging.getLogger("eventface").warning("bucket check failed: %s", e)
    yield


app = FastAPI(title="EventFace API", docs_url="/api/docs", openapi_url="/api/openapi.json", lifespan=lifespan)
app.include_router(auth.router)
app.include_router(events.router)
app.include_router(guest.router)


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException):
    detail = exc.detail if isinstance(exc.detail, dict) else {"code": "error", "message": str(exc.detail)}
    return JSONResponse(detail, status_code=exc.status_code, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    field = ".".join(str(x) for x in first.get("loc", [])[1:])
    return JSONResponse({"code": "invalid", "message": f"{field}: {first.get('msg', 'invalid')}".strip(": "),
                         "errors": [{"loc": e.get("loc"), "msg": e.get("msg")} for e in exc.errors()]},
                        status_code=422)


@app.get("/api/health")
def health():
    return {"ok": True}
