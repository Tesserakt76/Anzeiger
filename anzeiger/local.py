"""Lokale Dateien und Verzeichnisse (file:-Adressen) lesen.

Liefert dieselbe Antwort wie ein Seitenabruf (net.Response), damit Anzeige, Quelltext und
Bilder ohne Sonderwege funktionieren. Verzeichnisse erscheinen als Liste ihrer Einträge.
"""

from __future__ import annotations

import mimetypes
import os
from pathlib import Path
from urllib.parse import quote, unquote_to_bytes, urlsplit, urlunsplit

from . import net
from .i18n import t
from .pages import directory_page

# Endungen, die mimetypes nicht überall kennt
_TYPES = {".webp": "image/webp", ".md": "text/markdown", ".xhtml": "application/xhtml+xml"}
_SNIFF_BYTES = 4096


def path_url(text: str) -> str:
    """file-Adresse zu einem eingegebenen Pfad (~ wird zum Benutzerverzeichnis)."""
    path = Path(text).expanduser().absolute()
    url = "file://" + quote(os.fsencode(path))
    return url + "/" if text.endswith("/") and not url.endswith("/") else url


def url_path(url: str) -> Path:
    """Pfad zu einer file-Adresse; FetchError, wenn sie auf einen anderen Rechner zeigt."""
    parts = urlsplit(url)
    if parts.netloc.lower() not in ("", "localhost"):
        raise net.FetchError(t("local.remote_host", host=parts.netloc))
    return Path(os.fsdecode(unquote_to_bytes(parts.path or "/")))


def read(url: str, max_bytes: int = net.MAX_PAGE_BYTES) -> net.Response:
    url = net.normalize_url(net.without_fragment(url))
    path = url_path(url)
    try:
        if path.is_dir():
            return _directory(url, path)
        if path.stat().st_size > max_bytes:
            raise net.FetchError(t("net.too_large", mb=max_bytes // (1024 * 1024)))
        body = path.read_bytes()
    except FileNotFoundError as error:
        raise net.FetchError(t("local.not_found", path=_shown(path))) from error
    except PermissionError as error:
        raise net.FetchError(t("local.permission", path=_shown(path))) from error
    except OSError as error:
        raise net.FetchError(t("local.read_failed", error=error.strerror or error)) from error
    if len(body) > max_bytes:   # während des Lesens gewachsen
        raise net.FetchError(t("net.too_large", mb=max_bytes // (1024 * 1024)))
    return net.Response(url=url, status=200, reason="OK", content_type=content_type(path, body),
                        charset=None, body=body)


def content_type(path: Path, body: bytes) -> str:
    """Inhaltstyp nach Dateiendung; ohne bekannte Endung Text, wenn es nach Text aussieht."""
    suffix = path.suffix.lower()
    guessed = _TYPES.get(suffix) or mimetypes.guess_type(path.name, strict=False)[0]
    if guessed:
        return guessed
    return "application/octet-stream" if b"\0" in body[:_SNIFF_BYTES] else "text/plain"


def _directory(url: str, path: Path) -> net.Response:
    """Verzeichnis als HTML-Seite; die Adresse endet immer auf „/“, damit relative Links stimmen."""
    parts = urlsplit(url)
    if not parts.path.endswith("/"):
        url = urlunsplit((parts.scheme, parts.netloc, parts.path + "/", "", ""))
    entries = []
    with os.scandir(path) as listing:
        for entry in listing:
            try:
                is_dir = entry.is_dir()
                info = entry.stat()
                size, modified = (None if is_dir else info.st_size), info.st_mtime
            except OSError:   # z.B. ein Verweis ins Leere
                is_dir, size, modified = False, None, None
            entries.append((_shown_name(entry.name), quote(os.fsencode(entry.name)), is_dir, size, modified))
    body = directory_page(_shown(path), path.parent != path, entries).encode("utf-8")
    return net.Response(url=url, status=200, reason="OK", content_type="text/html", charset="utf-8",
                        body=body)


def _shown_name(name: str) -> str:
    """Dateiname zum Anzeigen; Bytes, die kein UTF-8 sind, werden ersetzt."""
    return name.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


def _shown(path: Path) -> str:
    return _shown_name(str(path))
