"""The chat UI: three static files, no build step, a strict content-security policy.

The page may load only its own script and stylesheet and talk only to its own origin, so a
script injected through an answer could neither run nor phone home.
"""

from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

WEB_DIR = Path(__file__).resolve().parents[4] / "web"
FILES = {
    "index.html": "text/html; charset=utf-8",
    "app.js": "text/javascript; charset=utf-8",
    "styles.css": "text/css; charset=utf-8",
}
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'none'"
)

router = APIRouter(tags=["site"], include_in_schema=False)


def _serve(name: str) -> FileResponse:
    path = WEB_DIR / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(
        path,
        media_type=FILES[name],
        headers={
            "Content-Security-Policy": CSP,
            "Cache-Control": "no-cache",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        },
    )


@router.get("/")
def index() -> FileResponse:
    return _serve("index.html")


@router.get("/app.js")
def script() -> FileResponse:
    return _serve("app.js")


@router.get("/styles.css")
def stylesheet() -> FileResponse:
    return _serve("styles.css")
