"""FastAPI application: routes, auth, and request handling."""

from __future__ import annotations

from pathlib import Path
from typing import BinaryIO

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from .config import Settings, get_settings
from .database import Database, User
from .security import verify_password
from .storage import (
    StorageError,
    create_folder,
    delete_entry,
    human_size,
    list_directory,
    normalize_rel,
    prepare_upload_dest,
    rename_entry,
    resolve_file_for_download,
)

TEMPLATES_DIR = Path(__file__).parent / "templates"
STATIC_DIR = Path(__file__).parent / "static"

SPACE_MINE = "mine"
SPACE_SHARED = "shared"
VALID_SPACES = {SPACE_MINE, SPACE_SHARED}


def _flash(request: Request, message: str, category: str = "info") -> None:
    flashes = request.session.setdefault("_flashes", [])
    flashes.append({"category": category, "message": message})


def _pop_flashes(request: Request) -> list[dict[str, str]]:
    return request.session.pop("_flashes", [])


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    db = Database(settings.db_path)

    app = FastAPI(title="Family Vault", docs_url=None, redoc_url=None)
    app.state.settings = settings
    app.state.db = db
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.secret_key,
        session_cookie=settings.session_cookie,
        same_site="lax",
        max_age=14 * 24 * 3600,
    )
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
    templates.env.filters["human_size"] = human_size

    # -- helpers -----------------------------------------------------------

    def current_user(request: Request) -> User | None:
        user_id = request.session.get("user_id")
        if user_id is None:
            return None
        return db.get_user_by_id(int(user_id))

    def user_private_root(user: User) -> Path:
        root = settings.users_root / user.username
        root.mkdir(parents=True, exist_ok=True)
        return root

    def space_root(space: str, user: User) -> Path:
        if space == SPACE_SHARED:
            return settings.shared_root
        return user_private_root(user)

    def render(request: Request, template: str, context: dict[str, object]) -> HTMLResponse:
        merged: dict[str, object] = {
            "request": request,
            "user": current_user(request),
            "flashes": _pop_flashes(request),
        }
        merged.update(context)
        return templates.TemplateResponse(request, template, merged)

    def breadcrumbs(space: str, rel_path: str) -> list[dict[str, str]]:
        crumbs = [{"name": "Home", "path": ""}]
        accumulated: list[str] = []
        for part in [p for p in rel_path.split("/") if p]:
            accumulated.append(part)
            crumbs.append({"name": part, "path": "/".join(accumulated)})
        return crumbs

    # -- auth routes -------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request) -> Response:
        if current_user(request) is None:
            return RedirectResponse("/login", status_code=303)
        return RedirectResponse("/browse/shared", status_code=303)

    @app.get("/login", response_class=HTMLResponse)
    def login_form(request: Request) -> Response:
        if current_user(request) is not None:
            return RedirectResponse("/browse/shared", status_code=303)
        return render(request, "login.html", {"title": "Sign in"})

    @app.post("/login")
    def login_submit(
        request: Request,
        username: str = Form(...),
        password: str = Form(...),
    ) -> Response:
        user = db.get_user_by_username(username)
        if user is None or not verify_password(password, user.password_hash):
            _flash(request, "Incorrect username or password.", "error")
            return RedirectResponse("/login", status_code=303)
        request.session.clear()
        request.session["user_id"] = user.id
        _flash(request, f"Welcome back, {user.display_name}!", "success")
        return RedirectResponse("/browse/shared", status_code=303)

    @app.post("/logout")
    def logout(request: Request) -> Response:
        request.session.clear()
        return RedirectResponse("/login", status_code=303)

    # -- file browsing -----------------------------------------------------

    @app.get("/browse/{space}", response_class=HTMLResponse)
    def browse(request: Request, space: str, path: str = "") -> Response:
        user = current_user(request)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        if space not in VALID_SPACES:
            return RedirectResponse("/browse/shared", status_code=303)

        try:
            rel_path = normalize_rel(path)
            entries = list_directory(space_root(space, user), rel_path)
        except StorageError as exc:
            _flash(request, str(exc), "error")
            return RedirectResponse(f"/browse/{space}", status_code=303)

        parent_path = "/".join(rel_path.split("/")[:-1]) if rel_path else None
        return render(
            request,
            "browse.html",
            {
                "title": "My Files" if space == SPACE_MINE else "Family Shared",
                "space": space,
                "rel_path": rel_path,
                "parent_path": parent_path,
                "entries": entries,
                "crumbs": breadcrumbs(space, rel_path),
            },
        )

    @app.get("/download/{space}")
    def download(request: Request, space: str, path: str) -> Response:
        user = current_user(request)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        if space not in VALID_SPACES:
            return RedirectResponse("/browse/shared", status_code=303)
        try:
            file_path = resolve_file_for_download(space_root(space, user), path)
        except StorageError as exc:
            _flash(request, str(exc), "error")
            return RedirectResponse(f"/browse/{space}", status_code=303)
        return FileResponse(file_path, filename=file_path.name)

    @app.post("/upload/{space}")
    async def upload(
        request: Request,
        space: str,
        path: str = Form(""),
        files: list[UploadFile] = File(...),
    ) -> Response:
        user = current_user(request)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        if space not in VALID_SPACES:
            return RedirectResponse("/browse/shared", status_code=303)

        root = space_root(space, user)
        saved = 0
        for upload_file in files:
            if not upload_file.filename:
                continue
            try:
                dest = prepare_upload_dest(root, path, upload_file.filename)
            except StorageError as exc:
                _flash(request, str(exc), "error")
                continue
            with dest.open("wb") as buffer:
                await _stream_to_file(upload_file, buffer)
            saved += 1

        if saved:
            _flash(request, f"Uploaded {saved} file(s).", "success")
        return _redirect_to_browse(space, path)

    @app.post("/folders/{space}")
    def make_folder(
        request: Request,
        space: str,
        path: str = Form(""),
        name: str = Form(...),
    ) -> Response:
        user = current_user(request)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        if space not in VALID_SPACES:
            return RedirectResponse("/browse/shared", status_code=303)
        try:
            create_folder(space_root(space, user), path, name)
            _flash(request, f"Created folder '{name}'.", "success")
        except StorageError as exc:
            _flash(request, str(exc), "error")
        return _redirect_to_browse(space, path)

    @app.post("/delete/{space}")
    def delete(
        request: Request,
        space: str,
        path: str = Form(...),
        return_path: str = Form(""),
    ) -> Response:
        user = current_user(request)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        if space not in VALID_SPACES:
            return RedirectResponse("/browse/shared", status_code=303)
        try:
            delete_entry(space_root(space, user), path)
            _flash(request, "Deleted.", "success")
        except StorageError as exc:
            _flash(request, str(exc), "error")
        return _redirect_to_browse(space, return_path)

    @app.post("/rename/{space}")
    def rename(
        request: Request,
        space: str,
        path: str = Form(...),
        new_name: str = Form(...),
        return_path: str = Form(""),
    ) -> Response:
        user = current_user(request)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        if space not in VALID_SPACES:
            return RedirectResponse("/browse/shared", status_code=303)
        try:
            rename_entry(space_root(space, user), path, new_name)
            _flash(request, "Renamed.", "success")
        except StorageError as exc:
            _flash(request, str(exc), "error")
        return _redirect_to_browse(space, return_path)

    # -- admin -------------------------------------------------------------

    @app.get("/admin", response_class=HTMLResponse)
    def admin_page(request: Request) -> Response:
        user = current_user(request)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        if not user.is_admin:
            _flash(request, "You do not have permission to manage members.", "error")
            return RedirectResponse("/browse/shared", status_code=303)
        return render(
            request,
            "admin.html",
            {"title": "Family Members", "members": db.list_users()},
        )

    @app.post("/admin/users")
    def admin_create_user(
        request: Request,
        username: str = Form(...),
        display_name: str = Form(""),
        password: str = Form(...),
        is_admin: bool = Form(False),
    ) -> Response:
        user = current_user(request)
        if user is None or not user.is_admin:
            return RedirectResponse("/login", status_code=303)
        try:
            created = db.create_user(
                username, display_name, password, is_admin=is_admin
            )
            (settings.users_root / created.username).mkdir(parents=True, exist_ok=True)
            _flash(request, f"Added member '{created.username}'.", "success")
        except ValueError as exc:
            _flash(request, str(exc), "error")
        return RedirectResponse("/admin", status_code=303)

    @app.post("/admin/users/{user_id}/password")
    def admin_reset_password(
        request: Request,
        user_id: int,
        password: str = Form(...),
    ) -> Response:
        user = current_user(request)
        if user is None or not user.is_admin:
            return RedirectResponse("/login", status_code=303)
        try:
            db.set_password(user_id, password)
            _flash(request, "Password updated.", "success")
        except ValueError as exc:
            _flash(request, str(exc), "error")
        return RedirectResponse("/admin", status_code=303)

    @app.post("/admin/users/{user_id}/delete")
    def admin_delete_user(request: Request, user_id: int) -> Response:
        user = current_user(request)
        if user is None or not user.is_admin:
            return RedirectResponse("/login", status_code=303)
        if user.id == user_id:
            _flash(request, "You cannot delete your own account.", "error")
            return RedirectResponse("/admin", status_code=303)
        target = db.get_user_by_id(user_id)
        if target is not None:
            db.delete_user(user_id)
            _flash(request, f"Removed member '{target.username}'.", "success")
        return RedirectResponse("/admin", status_code=303)

    def _redirect_to_browse(space: str, path: str) -> RedirectResponse:
        clean = normalize_rel(path) if path else ""
        suffix = f"?path={clean}" if clean else ""
        return RedirectResponse(f"/browse/{space}{suffix}", status_code=303)

    return app


async def _stream_to_file(upload_file: UploadFile, buffer: BinaryIO) -> None:
    await upload_file.seek(0)
    while True:
        chunk = await upload_file.read(1024 * 1024)
        if not chunk:
            break
        buffer.write(chunk)
    await upload_file.close()


# Default ASGI app for `uvicorn app.main:app`.
app = create_app()
