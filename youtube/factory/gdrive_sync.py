"""Scoped Google Drive transport for YT_Factory."""

from __future__ import annotations

import hashlib
import mimetypes
import os
from pathlib import Path
from typing import Any

from dotenv import dotenv_values
from google.oauth2.credentials import Credentials as UserCredentials
from google.oauth2.service_account import Credentials as ServiceCredentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload

BOT_ENV = Path(__file__).resolve().parents[1] / "downloader-bot/.env"
OWNER_EMAIL = "mikmonetkin@gmail.com"
TOKEN_URI = "https://oauth2.googleapis.com/token"
SCOPES = ["https://www.googleapis.com/auth/drive"]
READ_SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
FOLDER_MIME = "application/vnd.google-apps.folder"
FIELDS = "id,name,mimeType,size,modifiedTime,md5Checksum,sha256Checksum,webViewLink"


def drive_settings() -> dict:
    # Read the file on each delivery so an authorization added after startup takes effect.
    return {**os.environ, **dotenv_values(BOT_ENV, interpolate=False)}


def _query_value(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _local_path(directory: Path, name: str) -> Path:
    path = directory / name
    if (not name or name in {".", ".."} or Path(name).name != name
            or not path.resolve().is_relative_to(directory.resolve())):
        raise ValueError("Недопустимое имя файла с Google Drive.")
    return path


class GDriveClient:
    def __init__(self, key_path: str | Path, root_folder_id: str, *, settings: dict | None = None) -> None:
        config = settings if settings is not None else drive_settings()
        root = (config.get("GDRIVE_YT_FACTORY_FOLDER_ID") or "").strip()
        if not root or root != root_folder_id:
            raise ValueError("Корневая папка Drive не совпадает с GDRIVE_YT_FACTORY_FOLDER_ID.")
        token = (config.get("GDRIVE_OAUTH_REFRESH_TOKEN") or "").strip()
        self._writable = bool(token)
        if token:
            client_id = config.get("GDRIVE_OAUTH_CLIENT_ID")
            secret = config.get("GDRIVE_OAUTH_CLIENT_SECRET")
            if not client_id or not secret:
                raise ValueError("Для записи в YT_Factory укажите OAuth Client ID и Client Secret.")
            creds = UserCredentials(
                token=None, refresh_token=token, token_uri=TOKEN_URI,
                client_id=client_id, client_secret=secret, scopes=SCOPES,
            )
        else:
            creds = ServiceCredentials.from_service_account_file(str(key_path), scopes=READ_SCOPES)
        self.service = build("drive", "v3", credentials=creds, cache_discovery=False)
        self.root_folder_id = root
        self._parents: dict[str, str] = {}
        self.inbox_id = self.ready_id = self.review_id = ""
        if self._writable:
            identity = self.service.about().get(fields="user(emailAddress,permissionId)").execute()["user"]
            root_data = self.file_metadata(root, "name,mimeType,ownedByMe")
            if (identity.get("emailAddress", "").casefold() != OWNER_EMAIL or not root_data.get("ownedByMe")
                    or root_data.get("name") != "YT_Factory" or root_data.get("mimeType") != FOLDER_MIME):
                raise ValueError("OAuth должен быть выдан владельцем папки YT_Factory.")

    def _require_write(self) -> None:
        if not self._writable:
            raise PermissionError("Для записи в YT_Factory требуется OAuth владельца. Сервисный аккаунт читает файлы.")

    def _children(self, parent_id: str, conditions: str = ""):
        # All calls start at the configured root or at a node found in this tree.
        q = f"'{_query_value(parent_id)}' in parents and trashed = false{conditions}"
        token = None
        while True:
            page = self.service.files().list(
                q=q, fields=f"nextPageToken,files({FIELDS})", pageSize=200, pageToken=token,
            ).execute()
            for item in page.get("files", []):
                self._parents[item["id"]] = parent_id
                yield item
            token = page.get("nextPageToken")
            if not token:
                return

    def _require_inside(self, item_id: str, *, folder: bool = False) -> None:
        if item_id == self.root_folder_id:
            return
        # Follow verified parent memberships, never a global files.get for an unknown ID.
        chain = [item_id]
        while chain[-1] in self._parents and self._parents[chain[-1]] not in chain:
            chain.append(self._parents[chain[-1]])
            if chain[-1] == self.root_folder_id:
                break
        if chain[-1] == self.root_folder_id:
            for parent, child in zip(reversed(chain[1:]), reversed(chain[:-1])):
                entry = next((entry for entry in self._children(parent) if entry["id"] == child), None)
                if not entry or (child != item_id or folder) and entry["mimeType"] != FOLDER_MIME:
                    break
            else:
                return
        if any(entry["id"] == item_id and (not folder or entry["mimeType"] == FOLDER_MIME)
               for entry in self._tree()):
            return
        raise PermissionError("Файл или папка находятся вне доступного дерева YT_Factory.")

    def _tree(self):
        pending = [self.root_folder_id]
        visited = set()
        while pending:
            parent = pending.pop()
            if parent in visited:
                continue
            visited.add(parent)
            for item in self._children(parent):
                if item["mimeType"] == FOLDER_MIME:
                    pending.append(item["id"])
                yield item

    def file_metadata(self, file_id: str, fields: str) -> dict:
        self._require_inside(file_id)
        return self.service.files().get(fileId=file_id, fields=fields, supportsAllDrives=True).execute()

    def folder_link(self, folder_id: str) -> str:
        self._require_inside(folder_id, folder=True)
        meta = self.file_metadata(folder_id, "webViewLink")
        return meta.get("webViewLink") or f"https://drive.google.com/drive/folders/{folder_id}"

    def ensure_subfolder(self, parent_id: str, name: str) -> str:
        self._require_inside(parent_id, folder=True)
        conditions = f" and name = '{_query_value(name)}' and mimeType = '{FOLDER_MIME}'"
        found = list(self._children(parent_id, conditions))
        if len(found) > 1:
            raise ValueError(f"В YT_Factory несколько папок с именем {name}.")
        if found:
            return found[0]["id"]
        self._require_write()
        meta = {"name": name, "mimeType": FOLDER_MIME, "parents": [parent_id]}
        created = self.service.files().create(body=meta, fields="id").execute()["id"]
        self._parents[created] = parent_id
        return created

    def ensure_structure(self) -> tuple[str, str, str]:
        self.inbox_id = self.ensure_subfolder(self.root_folder_id, "YouTube_Inbox")
        self.ready_id = self.ensure_subfolder(self.root_folder_id, "YouTube_Ready")
        self.review_id = self.ensure_subfolder(self.root_folder_id, "YouTube_Review")
        return self.inbox_id, self.ready_id, self.review_id

    def list_children(self, folder_id: str) -> list[dict[str, Any]]:
        self._require_inside(folder_id, folder=True)
        return list(self._children(folder_id))

    def list_inbox_projects(self) -> list[dict[str, Any]]:
        if not self.inbox_id:
            self.ensure_structure()
        return [f for f in self.list_children(self.inbox_id) if f["mimeType"] == FOLDER_MIME]

    def _download_file(self, item_id: str, path: Path) -> None:
        self._require_inside(item_id)
        req = self.service.files().get_media(fileId=item_id)
        with path.open("wb") as output:
            download = MediaIoBaseDownload(output, req, chunksize=4 * 1024 * 1024)
            done = False
            while not done:
                _, done = download.next_chunk()

    def download_folder(self, folder_id: str, local_dir: Path) -> None:
        items = self.list_children(folder_id)
        local_dir.mkdir(parents=True, exist_ok=True)
        for item in items:
            path = _local_path(local_dir, item["name"])
            if item["mimeType"] == FOLDER_MIME:
                self.download_folder(item["id"], path)
            elif item["mimeType"] != "application/vnd.google-apps.shortcut":
                self._download_file(item["id"], path)

    def upload_file(self, local_path: Path, parent_id: str) -> tuple[str, str]:
        self._require_write()
        self._require_inside(parent_id, folder=True)
        mime, _ = mimetypes.guess_type(str(local_path))
        media = MediaFileUpload(str(local_path), mimetype=mime or "application/octet-stream",
                                resumable=True, chunksize=8 * 1024 * 1024)
        meta = {"name": local_path.name, "parents": [parent_id]}
        req = self.service.files().create(body=meta, media_body=media, fields="id,webViewLink")
        response = None
        while response is None:
            _, response = req.next_chunk()
        file_id = response["id"]
        self._parents[file_id] = parent_id
        return file_id, response.get("webViewLink") or f"https://drive.google.com/file/d/{file_id}/view"

    def upload_file_once(self, local_path: Path, parent_id: str) -> tuple[str, str]:
        """Reuse identical uploads from a previous attempt."""
        self._require_write()
        self._require_inside(parent_id, folder=True)
        matches = list(self._children(parent_id, f" and name = '{_query_value(local_path.name)}'"))
        if not matches:
            return self.upload_file(local_path, parent_id)
        with local_path.open("rb") as source:
            checksum = hashlib.file_digest(source, "md5").hexdigest()
        if len(matches) != 1 or matches[0].get("md5Checksum") != checksum:
            raise ValueError(f"В Drive уже есть другой файл {local_path.name}. Сохранённая версия защищена.")
        file_id = matches[0]["id"]
        return file_id, matches[0].get("webViewLink") or f"https://drive.google.com/file/d/{file_id}/view"

    def update_contact_sheet(self, local_path: Path, parent_id: str) -> None:
        """Refresh the current sheet after the immutable version has been uploaded."""
        self._require_write()
        self._require_inside(parent_id, folder=True)
        matches = list(self._children(parent_id, " and name = 'draft_contact_sheet.jpg'"))
        if not matches:
            self.upload_file(local_path, parent_id)
            return
        if len(matches) != 1 or matches[0]["mimeType"] != "image/jpeg":
            raise ValueError("Неоднозначный draft_contact_sheet.jpg в папке выпуска.")
        with local_path.open("rb") as source:
            if matches[0].get("md5Checksum") == hashlib.file_digest(source, "md5").hexdigest():
                return
        media = MediaFileUpload(str(local_path), mimetype="image/jpeg")
        self.service.files().update(fileId=matches[0]["id"], media_body=media, fields="id").execute()

    def private_readers(self, file_id: str) -> list[dict[str, Any]]:
        self._require_inside(file_id)
        readers = []
        token = None
        while True:
            result = self.service.permissions().list(
                fileId=file_id, pageToken=token, supportsAllDrives=True,
                fields="nextPageToken,permissions(id,type,role,emailAddress,deleted)",
            ).execute()
            readers.extend(p for p in result.get("permissions", []) if not p.get("deleted"))
            token = result.get("nextPageToken")
            if not token:
                return readers

    def move_folder(self, folder_id: str, old_parent_id: str, new_parent_id: str) -> None:
        self._require_write()
        self._require_inside(old_parent_id, folder=True)
        self._require_inside(new_parent_id, folder=True)
        if folder_id == self.root_folder_id or not any(
                item["id"] == folder_id and item["mimeType"] == FOLDER_MIME
                for item in self._children(old_parent_id)):
            raise PermissionError("Перемещать можно только вложенные папки YT_Factory.")
        self.service.files().update(fileId=folder_id, addParents=new_parent_id,
                                    removeParents=old_parent_id, fields="id,parents").execute()
        self._parents[folder_id] = new_parent_id

    def find_folder_by_name(self, name: str) -> str | None:
        return next((item["id"] for item in self._tree()
                     if item["mimeType"] == FOLDER_MIME and item["name"] == name), None)

    def download_images_from_folder(self, folder_id: str, local_dir: Path) -> int:
        items = self.list_children(folder_id)
        local_dir.mkdir(parents=True, exist_ok=True)
        count = 0
        for item in items:
            if not item["mimeType"].startswith("image/"):
                continue
            name = item["name"]
            if Path(name).suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
                continue
            path = _local_path(local_dir, name)
            if not path.exists():
                self._download_file(item["id"], path)
                count += 1
        return count

    def upload_dir(self, local_dir: Path, parent_id: str) -> int:
        self._require_write()
        count = 0
        for item in sorted(local_dir.iterdir()):
            if item.is_file():
                self.upload_file(item, parent_id)
                count += 1
        return count
