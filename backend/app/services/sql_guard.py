import re

IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")

# Dangerous operations blocked on the unified /v1/query endpoint
_BLOCKED_SQL_PATTERNS = [
    re.compile(r"\bDROP\s+(?:DATABASE|SCHEMA|ROLE|USER|TABLESPACE|EXTENSION)\b", re.IGNORECASE),
    re.compile(r"\bCREATE\s+(?:DATABASE|ROLE|USER|EXTENSION)\b", re.IGNORECASE),
    re.compile(r"\bALTER\s+(?:SYSTEM|ROLE|USER|DATABASE)\b", re.IGNORECASE),
    re.compile(r"\bGRANT\b|\bREVOKE\b", re.IGNORECASE),
    re.compile(r"\bTRUNCATE\b", re.IGNORECASE),
    re.compile(r"\bCOPY\b.*\bPROGRAM\b", re.IGNORECASE | re.DOTALL),
    re.compile(r"\bpg_read_file\b|\bpg_read_binary_file\b|\bpg_ls_dir\b|\bpg_terminate_backend\b|\bpg_cancel_backend\b", re.IGNORECASE),
    re.compile(r"\blo_import\b|\blo_export\b", re.IGNORECASE),
    re.compile(r"\bSET\s+(?:SESSION\s+AUTHORIZATION|ROLE)\b", re.IGNORECASE),
    re.compile(r"\bDO\s+\$", re.IGNORECASE),
]

_WRITE_START_RE = re.compile(r"^\s*(?:INSERT|UPDATE|DELETE|CREATE|ALTER|DROP|MERGE|CALL|VACUUM|REINDEX)\b", re.IGNORECASE)
_READ_START_RE = re.compile(r"^\s*(?:SELECT|WITH|EXPLAIN|SHOW)\b", re.IGNORECASE)


class SqlSecurityError(ValueError):
    """Raised when an identifier or SQL query violates gateway safety rules."""


def validate_identifier(name: str, kind: str = "identifier") -> str:
    if not name or not IDENT_RE.match(name) or len(name) > 128:
        raise SqlSecurityError(f"Invalid {kind} '{name}'. Only alphanumeric characters and underscores are allowed.")
    return name


def quote_identifier(name: str, kind: str = "identifier") -> str:
    valid = validate_identifier(name, kind)
    return f'"{valid}"'


def _strip_comments_and_strings(sql: str) -> str:
    # Remove single-quoted strings and SQL comments to inspect statement count & keywords safely
    no_strings = re.sub(r"'(?:''|[^'])*'", "''", sql)
    no_line_comments = re.sub(r"--[^\n]*", " ", no_strings)
    no_block_comments = re.sub(r"/\*.*?\*/", " ", no_line_comments, flags=re.DOTALL)
    return no_block_comments.strip()


def validate_query_sql(sql: str, *, read_only: bool = True) -> str:
    if not sql or not sql.strip():
        raise SqlSecurityError("SQL query cannot be empty.")

    stripped = _strip_comments_and_strings(sql)
    if not stripped:
        raise SqlSecurityError("SQL query contains no executable statement.")

    # Reject multi-statement queries (allow a single trailing semicolon)
    body = stripped.rstrip(";").strip()
    if ";" in body:
        raise SqlSecurityError("Multiple SQL statements in a single request are not allowed.")

    for pattern in _BLOCKED_SQL_PATTERNS:
        if pattern.search(body):
            raise SqlSecurityError("Query contains a restricted or dangerous SQL operation.")

    if read_only:
        if _WRITE_START_RE.match(body) or not _READ_START_RE.match(body):
            raise SqlSecurityError(
                "Only read-only queries (SELECT, WITH, EXPLAIN, SHOW) are permitted when read_only=true."
            )
        # Also block write CTEs like WITH x AS (DELETE ...)
        if re.search(r"\b(INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM)\b", body, re.IGNORECASE):
            raise SqlSecurityError("Data-modifying CTEs are not permitted in read-only mode.")
    else:
        if not (_READ_START_RE.match(body) or re.match(r"^\s*(?:INSERT|UPDATE|DELETE)\b", body, re.IGNORECASE)):
            raise SqlSecurityError("Only SELECT, INSERT, UPDATE, or DELETE statements are allowed via /v1/query.")

    return sql.strip().rstrip(";")
