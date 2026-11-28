"""Full-text search over the library: `tracks_fts` (FTS5) with its triggers.

The plain `LIKE` of `/api/search` folds ASCII only and cannot rank, so Cyrillic case and typos used to need a scan
of the whole `tracks` table. `unicode61` folds every script's case and `bm25()` orders by relevance; the table is an
external-content one (`content='tracks'`), so it stores no copy of the text and the triggers below keep it in step
with `tracks` — including rows written by the Hub itself (downloads, uploads, tagging, imports).

Revision ID: b3f7a1c92d08
Revises: e5d9a3b7c104
Create Date: 2026-11-18 14:00:00
"""
from typing import Sequence, Union

from alembic import op

revision: str = "b3f7a1c92d08"
down_revision: Union[str, None] = "e5d9a3b7c104"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = ("title", "artist", "album")


def upgrade() -> None:
    op.execute(
        "CREATE VIRTUAL TABLE tracks_fts USING fts5("
        "title, artist, album, "
        "content='tracks', content_rowid='id', "
        "tokenize=\"unicode61 remove_diacritics 2\")"
    )
    # the library already in the DB: fill the index once
    op.execute(
        "INSERT INTO tracks_fts(rowid, title, artist, album) "
        "SELECT id, title, artist, album FROM tracks"
    )
    # every write that reaches `tracks` (the Hub is the only writer) updates the index
    op.execute(
        "CREATE TRIGGER tracks_fts_ai AFTER INSERT ON tracks BEGIN "
        "INSERT INTO tracks_fts(rowid, title, artist, album) "
        "VALUES (new.id, new.title, new.artist, new.album); END"
    )
    op.execute(
        "CREATE TRIGGER tracks_fts_ad AFTER DELETE ON tracks BEGIN "
        "INSERT INTO tracks_fts(tracks_fts, rowid, title, artist, album) "
        "VALUES ('delete', old.id, old.title, old.artist, old.album); END"
    )
    op.execute(
        "CREATE TRIGGER tracks_fts_au AFTER UPDATE ON tracks BEGIN "
        "INSERT INTO tracks_fts(tracks_fts, rowid, title, artist, album) "
        "VALUES ('delete', old.id, old.title, old.artist, old.album); "
        "INSERT INTO tracks_fts(rowid, title, artist, album) "
        "VALUES (new.id, new.title, new.artist, new.album); END"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS tracks_fts_au")
    op.execute("DROP TRIGGER IF EXISTS tracks_fts_ad")
    op.execute("DROP TRIGGER IF EXISTS tracks_fts_ai")
    op.execute("DROP TABLE IF EXISTS tracks_fts")
