"""Subtitle/transcript file connector for audio and video sources (execution plan phase 1).

Offline and free: it reads an SRT or WebVTT file the user already has (exported captions or a transcript
they made). It does NOT transcribe media and calls no provider. Cue timestamps are used only to recognise
cues and are not stored (the item model has no field for them). Cue text is joined with spaces so sentences
that span cues stay whole for unit building. Consecutive identical cues (rolling captions) are collapsed.
"""
import hashlib
import re

from app.domain.source_errors import SourceError
from app.domain.source_ingest import ImportedItem

CONNECTOR_KIND = "transcript"
_TIME = re.compile(r"^\s*(?:\d{1,2}:)?\d{1,2}:\d{2}[.,]\d{1,3}\s*-->\s*(?:\d{1,2}:)?\d{1,2}:\d{2}[.,]\d{1,3}")
_TAGS = re.compile(r"<[^>\n]{0,100}>|\{\\[^}\n]{0,100}\}")
_SKIP_BLOCK = ("NOTE", "STYLE", "REGION")


def parse_cues(text: str) -> list[str]:
    cues, cur, in_cue, skipping = [], [], False, False
    for raw in text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n") + [""]:
        line = raw.strip()
        if not line:                                   # blank line ends a block
            if in_cue and cur:
                cues.append(" ".join(cur))
            cur, in_cue, skipping = [], False, False
            continue
        if skipping:
            continue
        if _TIME.match(line):
            in_cue, cur = True, []
            continue
        if not in_cue:
            if line.split(" ", 1)[0].rstrip(":") in _SKIP_BLOCK:
                skipping = True                        # VTT NOTE/STYLE/REGION block
            continue                                   # WEBVTT header, cue number or identifier
        line = _TAGS.sub("", line).strip()
        if line:
            cur.append(line)
    out = []
    for c in cues:
        if not out or out[-1] != c:
            out.append(c)
    return out


def import_transcript(document_id: str, text: str, title: str = "") -> list[ImportedItem]:
    if not document_id or not document_id.strip():
        raise ValueError("document_id is required")
    if not any(_TIME.match(l) for l in text.splitlines()):
        raise SourceError("CONTENT_UNREADABLE")        # not an SRT/VTT file
    body = " ".join(parse_cues(text)).strip()
    if not body:
        raise SourceError("CONTENT_EMPTY")
    return [ImportedItem(external_id=document_id.strip(), title=title or document_id.strip(), content=body,
                         content_sha256=hashlib.sha256(body.encode("utf-8")).hexdigest(), mime_type="text/plain")]
