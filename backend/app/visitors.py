"""Online, each browser gets a private import list. Visitors are also counted by internet connection for the daily limits."""
import hashlib
import ipaddress
import secrets

from fastapi import Request, Response

from .config import settings

COOKIE, HOURS = "visitor", 24


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def known(request: Request) -> str | None:
    """Whose imports to show. On your own computer there is one list, with an empty owner."""
    if not settings.vercel:
        return ""
    mark = request.cookies.get(COOKIE) or ""
    return _hash(mark) if len(mark) >= 32 else None


def get(request: Request, response: Response) -> str:
    """The same, but gives a new browser its private mark. Only the mark's hash is stored."""
    if not settings.vercel:
        return ""
    mark = request.cookies.get(COOKIE) or ""
    if len(mark) < 32:
        mark = secrets.token_urlsafe(32)
    response.set_cookie(COOKIE, mark, max_age=HOURS * 3600, httponly=True, samesite="strict", secure=True, path="/api")
    return _hash(mark)


def network(request: Request) -> str:
    """Stands for the visitor's internet connection. The address itself is never stored."""
    if not settings.vercel:
        return ""
    address = request.headers.get("x-vercel-forwarded-for", "").split(",")[0].strip()  # Vercel fills this in itself
    try:
        ip = ipaddress.ip_address(address)
        if ip.version == 6:  # one home usually has a whole /64 block
            address = str(ipaddress.ip_network(f"{ip}/64", strict=False))
    except ValueError:
        pass
    return _hash(f"{settings.turso_auth_token}|{address}")
