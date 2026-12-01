from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from app import auth

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginIn(BaseModel):
    password: str
    remember: bool = True


class AuthStatus(BaseModel):
    enabled: bool
    authenticated: bool


def _is_https(request: Request) -> bool:
    # Behind Cloudflare Tunnel the app sees plain HTTP; the original scheme is in X-Forwarded-Proto.
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").lower() == "https"


@router.get("/status", response_model=AuthStatus)
def status(request: Request) -> AuthStatus:
    cfg = auth.load_config()
    return AuthStatus(
        enabled=cfg.enabled,
        authenticated=(not cfg.enabled) or auth.session_valid(request.cookies.get(auth.COOKIE_NAME)),
    )


@router.post("/login", response_model=AuthStatus)
def login(body: LoginIn, request: Request, response: Response) -> AuthStatus:
    cfg = auth.load_config()
    if not cfg.enabled:
        return AuthStatus(enabled=False, authenticated=True)
    wait = auth.throttle.retry_after()
    if wait > 0:
        raise HTTPException(429, f"Too many attempts. Try again in {int(wait) + 1} s.", headers={"Retry-After": str(int(wait) + 1)})
    ok = auth.verify_password(body.password, cfg.password_hash or "")
    auth.throttle.record(ok)
    if not ok:
        raise HTTPException(401, "Wrong password")
    days = auth.SESSION_DAYS if body.remember else 1
    response.set_cookie(
        auth.COOKIE_NAME,
        auth.make_session(days),
        max_age=days * 86400 if body.remember else None,
        httponly=True,
        samesite="lax",
        secure=_is_https(request),
        path="/",
    )
    return AuthStatus(enabled=True, authenticated=True)


@router.post("/logout", response_model=AuthStatus)
def logout(response: Response) -> AuthStatus:
    response.delete_cookie(auth.COOKIE_NAME, path="/")
    return AuthStatus(enabled=auth.load_config().enabled, authenticated=False)
