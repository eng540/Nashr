"""Explicit text decoding: never silently garble Arabic sources."""
import codecs
import re

ALLOWED = {"utf-8", "utf-16", "utf-16-le", "utf-16-be", "cp1256", "iso8859-6"}


def _norm(name: str) -> str:
    return codecs.lookup(name.strip().strip("\"'").lower()).name


def sniff_declared(data: bytes, content_type: str | None = None) -> str | None:
    """Charset from the HTTP header, else an HTML meta or XML declaration in the first 2KB."""
    if content_type:
        m = re.search(r"charset=([\w.-]+)", content_type, re.I)
        if m:
            return m.group(1)
    head = data[:2048].decode("ascii", "ignore")
    m = re.search(r"<meta[^>]+charset=[\"']?\s*([\w.-]+)", head, re.I)
    return m.group(1) if m else None


def decode_bytes(data: bytes, declared: str | None = None) -> str:
    """BOM wins, then a declared supported charset, then strict UTF-8.
    Anything else is an explicit error rather than replacement-character garble."""
    if data.startswith(codecs.BOM_UTF8):
        return data[3:].decode("utf-8")
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16")
    if declared:
        try:
            enc = _norm(declared)
        except LookupError:
            raise ValueError("unsupported declared encoding") from None
        if enc not in ALLOWED:
            raise ValueError("unsupported declared encoding")
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            raise ValueError("content does not match its declared encoding") from None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("undeclared non-UTF-8 encoding; declare a supported charset") from None
