package com.wibemusic.client

import android.content.Context
import android.os.Handler
import android.os.Looper
import com.wibemusic.client.providers.Fetch
import com.wibemusic.client.providers.Found
import com.wibemusic.client.providers.Hitmox
import com.wibemusic.client.providers.Muzofond
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Callable
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/**
 * Поиск музыки прямо на телефоне: без ПК и без Hub.
 *
 * Источники — ru.hitmox.net и muzofond (обычные HTTP-страницы). Оба опрашиваются параллельно в двух потоках с
 * общим бюджетом [BUDGET_MS]: медленный не задерживает быстрый, а мёртвое зеркало просто пропускается.
 * Результаты на минуту кешируются в памяти, чтобы листание выдачи не дёргало сайты заново.
 */
object NativeSearch {

    private const val BUDGET_MS = 9000L
    private const val CACHE_MS = 60_000L

    private val pool = Executors.newFixedThreadPool(2)
    private val cache = object : LinkedHashMap<String, Pair<Long, List<Found>>>(8, 0.75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, Pair<Long, List<Found>>>?): Boolean =
            size > 24
    }

    fun search(query: String, limit: Int = 20): List<Found> {
        val key = query.trim().lowercase()
        if (key.isEmpty()) return emptyList()
        synchronized(cache) {
            cache[key]?.let { (at, items) ->
                if (System.currentTimeMillis() - at < CACHE_MS) return items
            }
        }
        val jobs = listOf(
            Callable { runCatching { Hitmox.search(query, limit) }.getOrDefault(emptyList()) },
            Callable { runCatching { Muzofond.search(query, limit) }.getOrDefault(emptyList()) },
        )
        val futures = pool.invokeAll(jobs, BUDGET_MS, TimeUnit.MILLISECONDS)
        val found = ArrayList<Found>()
        for (f in futures) {
            if (f.isCancelled) continue
            runCatching { found.addAll(f.get()) }
        }
        val ranked = rank(found, key).take(limit)
        synchronized(cache) { cache[key] = System.currentTimeMillis() to ranked }
        return ranked
    }

    /** Сначала то, где запрос совпал целиком, потом частичные совпадения: как в обычном поиске. */
    private fun rank(items: List<Found>, query: String): List<Found> {
        val words = query.split(' ', '-', ',').filter { it.length > 1 }
        fun score(f: Found): Int {
            val hay = (f.artist + " " + f.title).lowercase()
            if (hay.contains(query)) return 0
            val hits = words.count { hay.contains(it) }
            return if (hits == words.size) 1 else if (hits > 0) 2 else 3
        }
        return Fetch.uniqueByTitle(items.sortedWith(compareBy({ score(it) }, { it.artist.lowercase() })))
    }
}

/**
 * Скачивание найденного на телефон: поток в `filesDir/library/<исполнитель>/<название>.<ext>` плюс обложка.
 *
 * Ставит трек в локальную библиотеку (`OfflineStore`) с `ref` вида `hitmox:<id>`/`muzofond:<id>`, поэтому он
 * сразу играет в автономном режиме и попадает в `.zip`-сохранение.
 */
object NativeDownload {

    private val main = Handler(Looper.getMainLooper())

    fun save(context: Context, found: Found, onDone: (OfflineTrack?, String?) -> Unit) {
        Thread {
            try {
                val track = download(context, found)
                main.post { onDone(track, null) }
            } catch (e: Exception) {
                main.post { onDone(null, e.message ?: e.javaClass.simpleName) }
            }
        }.start()
    }

    private fun download(context: Context, found: Found): OfflineTrack {
        val store = OfflineStore.get(context)
        val dir = File(context.filesDir, "library/" + sanitize(found.artist))
        dir.mkdirs()
        val existing = store.byRef(found.ref)
        val target = existing?.file?.let { File(it) } ?: File(dir, sanitize(found.title) + guessExt(found.downloadUrl))
        target.delete()
        val part = File(target.path + ".part")

        var conn: HttpURLConnection? = null
        try {
            conn = (URL(found.downloadUrl).openConnection() as HttpURLConnection).apply {
                connectTimeout = 15000
                readTimeout = 30000
                instanceFollowRedirects = true
                setRequestProperty("User-Agent", "Mozilla/5.0 (Linux; Android 13) WibeMusic")
                found.pageUrl?.let { setRequestProperty("Referer", it) }
            }
            if (conn.responseCode !in 200..299) throw IllegalStateException("Источник ответил ${conn.responseCode}")
            val type = conn.contentType ?: ""
            conn.inputStream.use { input -> part.outputStream().use { out -> input.copyTo(out, 128 * 1024) } }
            if (part.length() < 20 * 1024) throw IllegalStateException("Источник отдал не аудио ($type)")
            if (!part.renameTo(target)) throw IllegalStateException("Не удалось сохранить файл")
        } finally {
            conn?.disconnect()
        }

        val cover = found.coverUrl?.let { saveCover(it, target) }
        val track = OfflineTrack(
            ref = found.ref,
            artist = found.artist,
            title = found.title,
            album = found.album,
            durationS = found.durationS,
            file = target.path,
            cover = cover,
            sizeBytes = target.length(),
        )
        store.upsert(track)
        return track
    }

    private fun saveCover(url: String, audio: File): String? {
        var conn: HttpURLConnection? = null
        return try {
            conn = (URL(url).openConnection() as HttpURLConnection).apply {
                connectTimeout = 8000
                readTimeout = 8000
                instanceFollowRedirects = true
                setRequestProperty("User-Agent", "Mozilla/5.0 (Linux; Android 13) WibeMusic")
            }
            if (conn.responseCode !in 200..299) return null
            val dest = File(audio.parentFile, audio.nameWithoutExtension + ".jpg")
            conn.inputStream.use { input -> dest.outputStream().use { input.copyTo(it, 64 * 1024) } }
            dest.path
        } catch (e: Exception) {
            null
        } finally {
            conn?.disconnect()
        }
    }

    private fun guessExt(url: String): String {
        val path = url.substringBefore('?').lowercase()
        return when {
            path.endsWith(".m4a") -> ".m4a"
            path.endsWith(".aac") -> ".aac"
            path.endsWith(".ogg") -> ".ogg"
            else -> ".mp3"
        }
    }

    private fun sanitize(name: String): String {
        val cleaned = name.replace(Regex("[\\\\/:*?\"<>|]"), "_").replace(Regex("\\s+"), " ").trim()
        return cleaned.take(90).ifBlank { "track" }
    }
}
