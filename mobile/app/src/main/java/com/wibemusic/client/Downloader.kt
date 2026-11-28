package com.wibemusic.client

import android.content.Context
import android.os.Handler
import android.os.Looper
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

/**
 * Сохранение трека в постоянное хранилище телефона (`filesDir/library/...`), а не в кэш WebView.
 *
 * Качает тот же поток, который приложение уже слушает (`/api/listen/stream?...&full=1`): Hub отдаёт файл с
 * поддержкой Range, поэтому запись идёт потоком и не требует места в памяти под целый трек.
 */
class Downloader(private val context: Context, private val store: OfflineStore) {

    private val main = Handler(Looper.getMainLooper())

    /** Колбэки приходят в главном потоке: интерфейс обновляется безопасно. */
    fun save(serverUrl: String, track: NativeTrackRequest, onDone: (OfflineTrack?, String?) -> Unit) {
        Thread {
            try {
                val result = download(serverUrl, track)
                main.post { onDone(result, null) }
            } catch (e: Exception) {
                main.post { onDone(null, e.message ?: e.javaClass.simpleName) }
            }
        }.start()
    }

    private fun download(serverUrl: String, track: NativeTrackRequest): OfflineTrack {
        val dir = File(context.filesDir, "library/" + sanitize(track.artist))
        dir.mkdirs()
        val existing = store.byRef(track.ref)
        var target: File? = null
        val url = URL(
            serverUrl.trimEnd('/') + "/api/listen/stream?ref=" +
                java.net.URLEncoder.encode(track.ref, "UTF-8") + "&full=1"
        )
        val conn = (url.openConnection() as HttpURLConnection).apply {
            connectTimeout = 15000
            readTimeout = 30000
            setRequestProperty("Accept", "audio/*")
            instanceFollowRedirects = true
            // Cookie сессии Hub: пишем только своё, иначе сервер отдаст 401
            setRequestProperty("Cookie", SessionCookies.header(context) ?: "")
        }
        try {
            if (conn.responseCode !in 200..299) {
                throw IllegalStateException("Сервер ответил ${conn.responseCode}. Войдите в приложение и повторите.")
            }
            val type = conn.contentType ?: ""
            if (!type.startsWith("audio/") && !type.contains("octet-stream")) {
                throw IllegalStateException("Источник отдал не аудио ($type) — попробуйте другой трек")
            }
            target = existing?.file?.let { File(it) }
                ?: File(dir, sanitize(track.title) + extensionFor(type))
            target!!.delete() // старая копия того же трека больше не нужна
            val part = File(target!!.path + ".part")
            conn.inputStream.use { input -> part.outputStream().use { out -> input.copyTo(out, 128 * 1024) } }
            if (!part.renameTo(target)) throw IllegalStateException("Не удалось сохранить файл на телефоне")
        } finally {
            conn.disconnect()
        }
        val saved = target ?: throw IllegalStateException("Файл не сохранился")
        val cover = track.coverUrl?.let { saveCover(serverUrl, it, dir) }
        val result = OfflineTrack(
            ref = track.ref,
            artist = track.artist,
            title = track.title,
            album = track.album,
            durationS = track.durationS,
            file = saved.path,
            cover = cover,
            sizeBytes = saved.length(),
        )
        store.upsert(result)
        return result
    }

    private fun saveCover(serverUrl: String, url: String, dir: File): String? {
        return try {
            // обложка приходит и относительным путём (`/api/library/albums/5/cover`): достраиваем адрес сервера
            val absolute = if (url.startsWith("http")) url else serverUrl.trimEnd('/') + "/" + url.trimStart('/')
            val conn = (URL(absolute).openConnection() as HttpURLConnection).apply {
                connectTimeout = 10000
                readTimeout = 15000
                setRequestProperty("Cookie", SessionCookies.header(context) ?: "")
            }
            conn.inputStream.use { input ->
                val ext = when {
                    conn.contentType?.contains("png") == true -> ".png"
                    conn.contentType?.contains("webp") == true -> ".webp"
                    else -> ".jpg"
                }
                val file = File(dir, "cover" + ext)
                file.outputStream().use { out -> input.copyTo(out, 64 * 1024) }
                file.path
            }
        } catch (e: Exception) {
            null // без обложки трек всё равно играет
        }
    }

    /** Расширение по типу ответа: m4a/mp3/opus — плеер Android открывает их напрямую. */
    private fun extensionFor(contentType: String): String = when {
        contentType.contains("mpeg") -> ".mp3"
        contentType.contains("opus") -> ".opus"
        contentType.contains("ogg") -> ".ogg"
        contentType.contains("flac") -> ".flac"
        contentType.contains("wav") -> ".wav"
        else -> ".m4a"
    }

    private fun sanitize(value: String): String {
        val cleaned = value.trim().map { ch ->
            if (ch.isLetterOrDigit() || ch == ' ' || ch == '-' || ch == '_' || ch == '(' || ch == ')' || ch == '.') ch
            else '_'
        }.joinToString("").trim().trimEnd('.')
        val name = cleaned.ifEmpty { "track" }
        return if (name.length > 80) name.substring(0, 80) else name
    }

    /** То, что присылает страница из WebView (JSON в `WibeMusicNative.saveTrack`). */
    data class NativeTrackRequest(
        val ref: String,
        val artist: String,
        val title: String,
        val album: String?,
        val durationS: Int?,
        val coverUrl: String?,
    ) {
        companion object {
            fun parse(json: String): NativeTrackRequest {
                val o = JSONObject(json)
                return NativeTrackRequest(
                    ref = o.optString("ref"),
                    artist = o.optString("artist", "Без исполнителя"),
                    title = o.optString("title", "Без названия"),
                    album = o.optString("album").ifEmpty { null },
                    durationS = if (o.isNull("duration_s")) null else o.optInt("duration_s"),
                    coverUrl = o.optString("cover_url").ifEmpty { null },
                )
            }
        }
    }
}

/** Куки сессии Hub, чтобы скачивание с телефона проходило под текущим пользователем. */
object SessionCookies {
    fun header(context: Context): String? {
        val cookies = android.webkit.CookieManager.getInstance().getCookie(serverOrigin(context) ?: return null)
        return cookies?.ifEmpty { null }
    }

    private fun serverOrigin(context: Context): String? {
        val url = context.getSharedPreferences("wibemusic", Context.MODE_PRIVATE)
            .getString("server_url", null) ?: return null
        return url.trimEnd('/')
    }
}
