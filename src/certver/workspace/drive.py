"""Read-only Drive access. File contents are kept in memory only, never written to disk."""

import io

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from pydantic import BaseModel, ConfigDict

from certver.workspace.retry import execute

MAX_DOWNLOAD_BYTES = 30 * 1024 * 1024
EXPORT_AS_PDF = {
    "application/vnd.google-apps.document",
    "application/vnd.google-apps.presentation",
    "application/vnd.google-apps.drawing",
}


class DriveFile(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    mime_type: str
    data: bytes


class FileTooLarge(Exception):
    pass


def service(creds: Credentials):
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def signed_in_email(svc) -> str:
    resp = execute(svc.about().get(fields="user(emailAddress)"))
    return resp["user"]["emailAddress"]


def download(svc, file_id: str) -> DriveFile:
    """Download a file (Google Docs/Slides/Drawings are exported as PDF)."""
    meta = execute(
        svc.files().get(fileId=file_id, fields="id,name,mimeType,size", supportsAllDrives=True)
    )
    mime = meta["mimeType"]
    if int(meta.get("size", 0)) > MAX_DOWNLOAD_BYTES:
        raise FileTooLarge(f"{meta['name']} is larger than {MAX_DOWNLOAD_BYTES // 2**20} MB")

    if mime in EXPORT_AS_PDF:
        data = execute(svc.files().export_media(fileId=file_id, mimeType="application/pdf"))
        mime = "application/pdf"
    else:
        data = _download_media(svc.files().get_media(fileId=file_id, supportsAllDrives=True))
    return DriveFile(id=file_id, name=meta["name"], mime_type=mime, data=data)


def _download_media(request) -> bytes:
    buf = io.BytesIO()
    downloader = MediaIoBaseDownload(buf, request)
    done = False
    while not done:
        _, done = downloader.next_chunk(num_retries=3)
        if buf.tell() > MAX_DOWNLOAD_BYTES:
            raise FileTooLarge(f"download exceeded {MAX_DOWNLOAD_BYTES // 2**20} MB")
    return buf.getvalue()
