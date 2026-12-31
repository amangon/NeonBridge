import pytest

from app.core.logging import scrub_secrets
from app.core.security import decrypt_secret, encrypt_secret, generate_api_key, hash_token
from app.services.sql_guard import SqlSecurityError, validate_identifier, validate_query_sql
from app.services.ssrf import ConnectionValidationError, validate_and_parse_postgres_uri


def test_encryption_roundtrip():
    uri = "postgresql://user:supersecret@ep-cool-host.us-east-2.aws.neon.tech/neondb?sslmode=require"
    encrypted = encrypt_secret(uri)
    assert encrypted != uri
    assert "supersecret" not in encrypted
    assert decrypt_secret(encrypted) == uri


def test_log_scrubbing():
    raw = "Error connecting to postgresql://admin:myPass99@ep-1.neon.tech/db with key nb_live_abcdefghijklmno123456"
    scrubbed = scrub_secrets(raw)
    assert "myPass99" not in scrubbed
    assert "nb_live_abcdefghijklmno" not in scrubbed


def test_api_key_generation_and_hashing():
    plaintext, prefix, digest = generate_api_key()
    assert plaintext.startswith("nb_live_")
    assert prefix.startswith("nb_live_")
    assert digest == hash_token(plaintext)
    assert plaintext not in digest


def test_ssrf_and_uri_validation():
    # Valid Neon URI
    parsed = validate_and_parse_postgres_uri(
        "postgres://neonuser:pass@ep-shiny-leaf.us-east-2.aws.neon.tech/neondb?sslmode=require"
    )
    assert parsed.host_display == "ep-shiny-leaf.us-east-2.aws.neon.tech"
    assert parsed.database_name == "neondb"
    assert parsed.ssl_mode == "require"

    # Blocks private / loopback / metadata targets
    for bad in [
        "postgresql://u:p@localhost/db?sslmode=require",
        "postgresql://u:p@127.0.0.1/db?sslmode=require",
        "postgresql://u:p@169.254.169.254/latest?sslmode=require",
        "postgresql://u:p@10.0.0.5/db?sslmode=require",
        "postgresql://u:p@192.168.1.10/db?sslmode=require",
        "http://ep-host.neon.tech/db",
        "postgresql://u:p@ep-host.neon.tech/db?sslmode=disable",
    ]:
        with pytest.raises(ConnectionValidationError):
            validate_and_parse_postgres_uri(bad, allow_private=False, require_ssl=True)


def test_sql_guard_blocks_dangerous_queries():
    assert validate_identifier("invoices_2026") == "invoices_2026"
    with pytest.raises(SqlSecurityError):
        validate_identifier("invoices; DROP TABLE users;--")

    assert validate_query_sql("SELECT id, total FROM invoices WHERE org_id = %s", read_only=True)

    for dangerous in [
        "SELECT 1; DROP TABLE users;",
        "DELETE FROM invoices WHERE id = 1",
        "DROP DATABASE neondb",
        "ALTER ROLE neonuser SUPERUSER",
        "COPY t TO PROGRAM 'id'",
        "SELECT pg_read_file('/etc/passwd')",
        "WITH d AS (DELETE FROM invoices RETURNING *) SELECT * FROM d",
    ]:
        with pytest.raises(SqlSecurityError):
            validate_query_sql(dangerous, read_only=True)
