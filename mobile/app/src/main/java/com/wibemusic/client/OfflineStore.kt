package com.wibemusic.client

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper

/**
 * Локальная библиотека телефона: что уже сохранено в `filesDir` и играет без интернета.
 *
 * Обычный SQLite (без ORM): строк десятки-тысячи, запросы простые, а лишние зависимости на телефоне ни к чему.
 */
class OfflineStore(context: Context) : SQLiteOpenHelper(context, DB_NAME, null, DB_VERSION) {

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            """
            CREATE TABLE tracks (
                ref        TEXT PRIMARY KEY,
                artist     TEXT NOT NULL,
                title      TEXT NOT NULL,
                album      TEXT,
                duration_s INTEGER,
                file       TEXT NOT NULL,
                cover      TEXT,
                size_bytes INTEGER NOT NULL DEFAULT 0,
                added_at   INTEGER NOT NULL
            )
            """.trimIndent()
        )
        db.execSQL("CREATE INDEX idx_tracks_artist ON tracks (artist, title)")
        createCatalog(db)
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        // сохранённая музыка важнее схемы: таблицу не пересоздаём
        if (oldVersion < 2) {
            runCatching { db.execSQL("ALTER TABLE tracks ADD COLUMN size_bytes INTEGER NOT NULL DEFAULT 0") }
        }
        if (oldVersion < 3) createCatalog(db)
    }

    /** Каталог всей библиотеки сервера: только метаданные, ни файлов, ни обложек — килобайты на тысячи треков. */
    private fun createCatalog(db: SQLiteDatabase) {
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS catalog (
                ref        TEXT PRIMARY KEY,
                artist     TEXT NOT NULL,
                title      TEXT NOT NULL,
                album      TEXT,
                album_id   INTEGER,
                duration_s INTEGER,
                year       INTEGER,
                track_no   INTEGER,
                synced_at  INTEGER NOT NULL
            )
            """.trimIndent()
        )
        db.execSQL("CREATE INDEX IF NOT EXISTS idx_catalog_artist ON catalog (artist, title)")
    }

    fun upsert(track: OfflineTrack) {
        val values = ContentValues().apply {
            put("ref", track.ref)
            put("artist", track.artist)
            put("title", track.title)
            put("album", track.album)
            put("duration_s", track.durationS)
            put("file", track.file)
            put("cover", track.cover)
            put("size_bytes", track.sizeBytes)
            put("added_at", System.currentTimeMillis())
        }
        writableDatabase.insertWithOnConflict("tracks", null, values, SQLiteDatabase.CONFLICT_REPLACE)
    }

    fun all(): List<OfflineTrack> {
        val out = ArrayList<OfflineTrack>()
        readableDatabase.rawQuery(
            "SELECT ref, artist, title, album, duration_s, file, cover, size_bytes FROM tracks ORDER BY artist, title",
            null
        ).use { c ->
            while (c.moveToNext()) {
                out.add(
                    OfflineTrack(
                        ref = c.getString(0),
                        artist = c.getString(1),
                        title = c.getString(2),
                        album = if (c.isNull(3)) null else c.getString(3),
                        durationS = if (c.isNull(4)) null else c.getInt(4),
                        file = c.getString(5),
                        cover = if (c.isNull(6)) null else c.getString(6),
                        sizeBytes = c.getLong(7),
                    )
                )
            }
        }
        return out
    }

    fun byRef(ref: String): OfflineTrack? {
        readableDatabase.rawQuery(
            "SELECT ref, artist, title, album, duration_s, file, cover, size_bytes FROM tracks WHERE ref = ?",
            arrayOf(ref)
        ).use { c ->
            if (!c.moveToFirst()) return null
            return OfflineTrack(
                ref = c.getString(0), artist = c.getString(1), title = c.getString(2),
                album = if (c.isNull(3)) null else c.getString(3),
                durationS = if (c.isNull(4)) null else c.getInt(4),
                file = c.getString(5), cover = if (c.isNull(6)) null else c.getString(6),
                sizeBytes = c.getLong(7),
            )
        }
    }

    fun remove(ref: String) {
        writableDatabase.delete("tracks", "ref = ?", arrayOf(ref))
    }

    fun totalBytes(): Long {
        readableDatabase.rawQuery("SELECT COALESCE(SUM(size_bytes), 0) FROM tracks", null).use { c ->
            return if (c.moveToFirst()) c.getLong(0) else 0
        }
    }

    // --- каталог сервера --------------------------------------------------------------------------

    /** Записать страницу каталога одной транзакцией: меньше fsync на телефоне, спокойнее батарея. */
    fun putCatalog(rows: List<CatalogTrack>): Int {
        if (rows.isEmpty()) return 0
        val db = writableDatabase
        val now = System.currentTimeMillis()
        db.beginTransaction()
        try {
            for (t in rows) {
                db.insertWithOnConflict(
                    "catalog", null,
                    ContentValues().apply {
                        put("ref", t.ref)
                        put("artist", t.artist)
                        put("title", t.title)
                        put("album", t.album)
                        put("album_id", t.albumId)
                        put("duration_s", t.durationS)
                        put("year", t.year)
                        put("track_no", t.trackNo)
                        put("synced_at", now)
                    },
                    SQLiteDatabase.CONFLICT_REPLACE,
                )
            }
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
        return rows.size
    }

    fun catalogCount(): Int {
        readableDatabase.rawQuery("SELECT COUNT(*) FROM catalog", null).use { c ->
            return if (c.moveToFirst()) c.getInt(0) else 0
        }
    }

    /** Поиск по каталогу: подстрочный, без FTS — на десятках тысяч строк LIKE по индексу достаточно. */
    fun searchCatalog(query: String, limit: Int = 200): List<CatalogTrack> {
        val needle = "%" + query.trim().lowercase() + "%"
        val sql = if (query.isBlank()) {
            "SELECT ref, artist, title, album, album_id, duration_s, year, track_no FROM catalog " +
                "ORDER BY artist, album, track_no, title LIMIT ?"
        } else {
            "SELECT ref, artist, title, album, album_id, duration_s, year, track_no FROM catalog " +
                "WHERE lower(artist) LIKE ? OR lower(title) LIKE ? OR lower(album) LIKE ? " +
                "ORDER BY artist, album, track_no, title LIMIT ?"
        }
        val args = if (query.isBlank()) arrayOf(limit.toString())
        else arrayOf(needle, needle, needle, limit.toString())
        val out = ArrayList<CatalogTrack>()
        readableDatabase.rawQuery(sql, args).use { c ->
            while (c.moveToNext()) {
                out.add(
                    CatalogTrack(
                        ref = c.getString(0), artist = c.getString(1), title = c.getString(2),
                        album = if (c.isNull(3)) null else c.getString(3),
                        albumId = if (c.isNull(4)) null else c.getLong(4),
                        durationS = if (c.isNull(5)) null else c.getInt(5),
                        year = if (c.isNull(6)) null else c.getInt(6),
                        trackNo = if (c.isNull(7)) null else c.getInt(7),
                    )
                )
            }
        }
        return out
    }

    fun clearCatalog() {
        writableDatabase.delete("catalog", null, null)
    }

    /** Убрать строки, которых сервер больше не отдаёт (трек удалён или переименован). */
    fun pruneCatalog(olderThanMs: Long): Int {
        return writableDatabase.delete("catalog", "synced_at < ?", arrayOf(olderThanMs.toString()))
    }

    companion object {
        private const val DB_NAME = "offline.db"
        private const val DB_VERSION = 3

        @Volatile
        private var instance: OfflineStore? = null

        /** Один экземпляр на процесс: локальный сервер и интерфейс обращаются к одной и той же базе. */
        fun get(context: Context): OfflineStore =
            instance ?: synchronized(this) {
                instance ?: OfflineStore(context.applicationContext).also { instance = it }
            }
    }
}

data class OfflineTrack(
    val ref: String,
    val artist: String,
    val title: String,
    val album: String?,
    val durationS: Int?,
    val file: String,
    val cover: String?,
    val sizeBytes: Long,
)

/** Строка каталога сервера: то, что видно в списках, но чего ещё нет на телефоне. */
data class CatalogTrack(
    val ref: String,
    val artist: String,
    val title: String,
    val album: String?,
    val albumId: Long?,
    val durationS: Int?,
    val year: Int?,
    val trackNo: Int?,
)
