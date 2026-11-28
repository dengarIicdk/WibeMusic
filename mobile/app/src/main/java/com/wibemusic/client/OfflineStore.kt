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
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        // сохранённая музыка важнее схемы: таблицу не пересоздаём
        if (oldVersion < 2) {
            runCatching { db.execSQL("ALTER TABLE tracks ADD COLUMN size_bytes INTEGER NOT NULL DEFAULT 0") }
        }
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

    companion object {
        private const val DB_NAME = "offline.db"
        private const val DB_VERSION = 2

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
