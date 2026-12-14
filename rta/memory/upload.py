"""The second step of a knowledge-base upload: the file, POSTed to the presigned form that
``knowledgebase_upload_document`` answers (``MemoryGateway.upload_document``).

Standard library only. The form's url and fields are a short-lived credential, so no error raised
here holds them: a failure is a :class:`TransportFailed` with a fixed message that holds at most the
HTTP status.
"""

from __future__ import annotations

import asyncio
import hashlib
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from typing import Any

from rta.memory.errors import TransportFailed

UPLOAD_TIMEOUT_SECONDS = 60.0


async def post_form(
    url: str, fields: Mapping[str, str], filename: str, data: bytes, content_type: str
) -> None:
    """POST ``data`` to a presigned upload form (multipart, the file last, as S3 requires).
    Only HTTPS. A failure raises :class:`TransportFailed` with a fixed message that holds at most
    the HTTP status: the url and the fields are a credential."""
    if urllib.parse.urlsplit(url).scheme != "https":
        raise TransportFailed("knowledgebase_upload_document", "the upload form is not HTTPS")
    body, boundary = multipart(fields, filename, data, content_type)
    request = urllib.request.Request(  # noqa: S310 - HTTPS checked above
        url, data=body, method="POST", headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}
    )
    status = await asyncio.to_thread(_send_form, request)
    if not 200 <= status < 300:
        raise TransportFailed("knowledgebase_upload_document", f"the file upload failed (HTTP {status})")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuses every redirect: urllib would follow one after a POST as a GET (possibly to an
    ``http:`` address), and its final 200 would look like a stored file."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None  # the 3xx answer is then raised as an HTTPError, a failed upload


def _send_form(request: urllib.request.Request) -> int:
    """The HTTP status of ``request``; 0 when no answer could be read. Nothing of the error is
    kept: it names the url or quotes the server (``http.client`` errors such as ``BadStatusLine``
    are neither ``OSError`` nor ``ValueError``, so every exception is caught)."""
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=UPLOAD_TIMEOUT_SECONDS) as answer:
            return int(answer.status)
    except urllib.error.HTTPError as error:
        return int(error.code)
    except Exception:  # every one: see the docstring
        return 0


def multipart(fields: Mapping[str, str], filename: str, data: bytes, content_type: str) -> tuple[bytes, str]:
    """A multipart/form-data body with ``fields`` and then the file (as ``file``), and its
    boundary: one that occurs nowhere in the parts."""
    boundary = "rta-" + hashlib.sha256(data).hexdigest()[:32]
    parts = [*fields.values(), *fields.keys(), filename]
    while any(boundary in part for part in parts) or boundary.encode() in data:
        boundary += "x"
    lines: list[bytes] = []
    for name, value in fields.items():
        lines += [f"--{boundary}".encode(), f'Content-Disposition: form-data; name="{name}"'.encode(), b"",
                  value.encode()]  # fmt: skip
    lines += [
        f"--{boundary}".encode(),
        f'Content-Disposition: form-data; name="file"; filename="{filename}"'.encode(),
        f"Content-Type: {content_type}".encode(),
        b"",
        data,
        f"--{boundary}--".encode(),
        b"",
    ]
    return b"\r\n".join(lines), boundary
