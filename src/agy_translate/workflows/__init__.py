"""Phase 3 academic workflows: arXiv download, batch folders, and Zotero library."""

from agy_translate.workflows.arxiv import download_arxiv_pdf, parse_arxiv_identifier
from agy_translate.workflows.batch import (
    BatchItemResult,
    BatchRunSummary,
    discover_batch_pdfs,
    run_batch_folder,
)
from agy_translate.workflows.zotero import ZoteroAttachment, ZoteroLibrary

__all__ = [
    "BatchItemResult",
    "BatchRunSummary",
    "ZoteroAttachment",
    "ZoteroLibrary",
    "discover_batch_pdfs",
    "download_arxiv_pdf",
    "parse_arxiv_identifier",
    "run_batch_folder",
]
