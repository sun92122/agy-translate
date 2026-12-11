"""Local Zotero library reader and translation sidecar indexer."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field


class ZoteroAttachment(BaseModel):
    """Resolved PDF attachment entry from a local Zotero library."""

    item_key: str
    parent_title: str
    filename: str
    pdf_path: str
    collections: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    zotero_uri: str


class ZoteroLibrary:
    """Safe read-only query interface over local Zotero `zotero.sqlite` and `storage/`."""

    def __init__(self, zotero_dir: Path | None = None) -> None:
        if zotero_dir is not None:
            self.zotero_dir = zotero_dir.expanduser().resolve()
        else:
            env_dir = os.environ.get("ZOTERO_DATA_DIR")
            self.zotero_dir = (
                Path(env_dir).expanduser().resolve()
                if env_dir
                else (Path.home() / "Zotero").resolve()
            )

    @property
    def sqlite_path(self) -> Path:
        """Return path to Zotero's primary SQLite database."""
        return self.zotero_dir / "zotero.sqlite"

    @property
    def storage_dir(self) -> Path:
        """Return path to Zotero's attachment storage folder."""
        return self.zotero_dir / "storage"

    def is_available(self) -> bool:
        """Return True if zotero.sqlite exists locally."""
        return self.sqlite_path.is_file()

    def _resolve_attachment_path(self, item_key: str, raw_path: str | None) -> Path | None:
        if not raw_path:
            return None
        if raw_path.startswith("storage:"):
            rel = raw_path.removeprefix("storage:")
            candidate = (self.storage_dir / item_key / rel).resolve()
            return candidate if candidate.is_file() else None
        candidate = Path(raw_path).expanduser().resolve()
        return candidate if candidate.is_file() else None

    def list_pdf_attachments(
        self,
        *,
        query: str | None = None,
        collection: str | None = None,
        tag: str | None = None,
        limit: int = 50,
    ) -> list[ZoteroAttachment]:
        """List local Zotero PDF attachments, copying zotero.sqlite first to avoid lock errors."""
        if not self.sqlite_path.is_file():
            raise FileNotFoundError(f"Zotero database not found: {self.sqlite_path}")

        with tempfile.TemporaryDirectory() as tmp_dir:
            snapshot = Path(tmp_dir) / "zotero_copy.sqlite"
            shutil.copy2(self.sqlite_path, snapshot)
            conn = sqlite3.connect(snapshot, timeout=15.0)
            conn.row_factory = sqlite3.Row
            try:
                rows = conn.execute(
                    """
                    SELECT
                        att.itemID AS att_item_id,
                        att.parentItemID AS parent_item_id,
                        att.path AS att_path,
                        it.key AS item_key,
                        parent_it.key AS parent_key,
                        COALESCE(title_val.value, '') AS parent_title
                    FROM itemAttachments att
                    JOIN items it ON it.itemID = att.itemID
                    LEFT JOIN items parent_it ON parent_it.itemID = att.parentItemID
                    LEFT JOIN itemData title_data ON title_data.itemID = att.parentItemID
                        AND title_data.fieldID = (
                            SELECT fieldID FROM fields WHERE fieldName = 'title' LIMIT 1
                        )
                    LEFT JOIN itemDataValues title_val
                        ON title_val.valueID = title_data.valueID
                    WHERE att.contentType = 'application/pdf'
                    ORDER BY it.itemID DESC
                    """
                ).fetchall()

                attachments: list[ZoteroAttachment] = []
                q_lower = query.lower().strip() if query else None
                col_lower = collection.lower().strip() if collection else None
                tag_lower = tag.lower().strip() if tag else None

                for row in rows:
                    item_key = str(row["item_key"])
                    resolved = self._resolve_attachment_path(item_key, row["att_path"])
                    if resolved is None:
                        continue

                    parent_id = row["parent_item_id"] or row["att_item_id"]

                    col_rows = conn.execute(
                        """
                        SELECT c.collectionName
                        FROM collectionItems ci
                        JOIN collections c ON c.collectionID = ci.collectionID
                        WHERE ci.itemID = ?
                        """,
                        (parent_id,),
                    ).fetchall()
                    collections = [str(r["collectionName"]) for r in col_rows]

                    tag_rows = conn.execute(
                        """
                        SELECT t.name
                        FROM itemTags itg
                        JOIN tags t ON t.tagID = itg.tagID
                        WHERE itg.itemID = ?
                        """,
                        (parent_id,),
                    ).fetchall()
                    tags = [str(r["name"]) for r in tag_rows]

                    parent_title = str(row["parent_title"] or resolved.stem).strip()
                    if q_lower and (
                        q_lower not in parent_title.lower()
                        and q_lower not in resolved.name.lower()
                        and q_lower not in item_key.lower()
                    ):
                        continue
                    if col_lower and not any(col_lower in c.lower() for c in collections):
                        continue
                    if tag_lower and not any(tag_lower in t.lower() for t in tags):
                        continue

                    uri_key = str(row["parent_key"] or item_key)
                    attachments.append(
                        ZoteroAttachment(
                            item_key=item_key,
                            parent_title=parent_title,
                            filename=resolved.name,
                            pdf_path=str(resolved),
                            collections=collections,
                            tags=tags,
                            zotero_uri=f"zotero://select/library/items/{uri_key}",
                        )
                    )
                    if len(attachments) >= limit:
                        break
                return attachments
            finally:
                conn.close()

    @staticmethod
    def write_translation_sidecar(
        attachment: ZoteroAttachment,
        *,
        job_id: str,
        outputs: dict[str, str],
        target_lang: str,
    ) -> Path:
        """Write an `agy_translation.json` sidecar file beside the Zotero attachment PDF."""
        pdf_path = Path(attachment.pdf_path)
        sidecar_path = pdf_path.parent / "agy_translation.json"
        payload = {
            "job_id": job_id,
            "item_key": attachment.item_key,
            "parent_title": attachment.parent_title,
            "target_lang": target_lang,
            "outputs": outputs,
            "zotero_uri": attachment.zotero_uri,
            "updated_at": datetime.now(UTC).isoformat(),
        }
        sidecar_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return sidecar_path
