"""Safe diagnostics for the local command and MCP boundaries."""

SAFE_CODES = {
    "CACHE_REPAIR_REQUIRED", "EVENT_ID_CONFLICT", "INVALID_INPUT", "LOCK_TIMEOUT", "NOT_FOUND", "NO_SNAPSHOT",
    "UNCONFIRMED_CLAIM", "UNSUPPORTED_PLATFORM", "UNSUPPORTED_SCHEMA", "UNSUPPORTED_SKILL",
}


def error_message(exc):
    if isinstance(exc, UnicodeError):
        return "INVALID_INPUT: Text must be valid UTF-8."
    if isinstance(exc, ValueError):
        message = str(exc)
        code, sep, _ = message.partition(": ")
        if sep and code in SAFE_CODES:
            return message
        return "INVALID_INPUT: Check the arguments and local data."
    if isinstance(exc, OSError):
        return "LOCAL_IO_ERROR: Could not access local files."
    return "INTERNAL_ERROR: The operation could not be completed."
