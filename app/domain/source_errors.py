"""Typed, secret-safe failure reasons for source sync.

SourceError carries a code and nothing else user-visible. last_error stores the
code only; the user-facing text is looked up from static messages here.
"""

MESSAGES = {
    "URL_NOT_ALLOWED": "The address is not a public http(s) address that can be fetched.",
    "DNS_FAILED": "The host name could not be resolved in time.",
    "FETCH_TIMEOUT": "The source took too long to respond.",
    "FETCH_HTTP_ERROR": "The source answered with an error.",
    "FETCH_FAILED": "The source could not be reached.",
    "TOO_LARGE": "The content is larger than the allowed size.",
    "TOO_MANY_REDIRECTS": "The source redirected too many times.",
    "ENCODING_UNSUPPORTED": "The text encoding is unsupported or was not declared.",
    "CONTENT_UNREADABLE": "The content could not be read as the expected format.",
    "CONTENT_EMPTY": "No readable text was found in the content.",
    "ARCHIVE_REJECTED": "The archive exceeds the allowed size, ratio or entry limits.",
    "DUPLICATE_ID": "The source contains items with the same identifier.",
    "INVALID_ITEM": "An imported item is missing a stable identifier.",
    "STORAGE_ERROR": "Saving the results failed; nothing was changed.",
    "SOURCE_BUSY": "A sync or upload of this source is already running; try again when it finishes.",
    "INTERNAL_ERROR": "The sync failed unexpectedly; nothing was changed.",
}


class SourceError(ValueError):
    def __init__(self, code: str):
        assert code in MESSAGES, code
        super().__init__(code)
        self.code = code


def reason_code(exc: BaseException) -> str:
    return exc.code if isinstance(exc, SourceError) else "INTERNAL_ERROR"


def user_message(code: str | None) -> str | None:
    return MESSAGES.get(code, MESSAGES["INTERNAL_ERROR"]) if code else None
