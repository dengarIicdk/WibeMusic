package com.wibemusic.client

import android.content.Context
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

/**
 * Выгрузка всей библиотеки сервера в локальный каталог телефона.
 *
 * Сервер отдаёт только метаданные (`/api/library/bulk`, страницы по [PAGE] штук), поэтому даже 10 тысяч
 * треков — это единицы мегабайт и несколько секунд. Файлы и обложки не качаются: трек играет прямо с
 * сервера, а на телефон попадает лишь то, что пользователь сохранил сам.
 *
 * Синхронизация однопоточная, с паузой между страницами: телефон не греется и не ест батарею. Работает в
 * фоновой службе ([SyncService]), пока пользователь не нажмёт «Стоп».
 */
object CatalogSync {

    const val PAGE = 500
    private const val PAUSE_MS = 250L

    @Volatile
    var running = false
        private set

    @Volatile
    var total = 0
        private set

    @Volatile
    var done = 0
        private set

    @Volatile
    var error: String? = null
        private set

    @Volatile
    var finishedAt = 0L
        private set

    @Volatile
    private var stopRequested = false

    private var worker: Thread? = null

    /** Запуск в фоне: повторный вызов во время работы ничего не меняет. */
    fun start(context: Context, serverUrl: String) {
        if (running) return
        synchronized(this) {
            if (running) return
            running = true
            stopRequested = false
            error = null
            done = 0
            total = 0
            finishedAt = 0L
            val app = context.applicationContext
            val thread = Thread({ run(app, serverUrl.trimEnd('/')) }, "catalog-sync")
            thread.isDaemon = true
            worker = thread
            thread.start()
        }
    }

    fun stop() {
        stopRequested = true
    }

    fun stateJson(context: Context): String {
        val store = OfflineStore.get(context)
        return JSONObject().apply {
            put("syncing", running)
            put("total", total)
            put("done", done)
            put("catalog", store.catalogCount())
            put("error", error ?: JSONObject.NULL)
            put("finished_at", finishedAt)
        }.toString()
    }

    private fun run(context: Context, base: String) {
        val store = OfflineStore.get(context)
        val cookie = SessionCookies.header(context) ?: ""
        val passStart = System.currentTimeMillis()
        try {
            while (!stopRequested) {
                val page = fetch("$base/api/library/bulk?offset=$done&limit=$PAGE", cookie)
                    ?: throw IllegalStateException(lastError ?: "сервер не ответил")
                total = page.optInt("total", total)
                val items = page.optJSONArray("items") ?: break
                if (items.length() == 0) break
                val rows = ArrayList<CatalogTrack>(items.length())
                for (i in 0 until items.length()) {
                    val o = items.optJSONObject(i) ?: continue
                    rows.add(
                        CatalogTrack(
                            ref = o.optString("ref"),
                            artist = o.optString("artist", "Без исполнителя"),
                            title = o.optString("title", ""),
                            album = if (o.isNull("album")) null else o.optString("album"),
                            albumId = if (o.isNull("album_id")) null else o.optLong("album_id"),
                            durationS = if (o.isNull("duration_s")) null else o.optInt("duration_s"),
                            year = if (o.isNull("year")) null else o.optInt("year"),
                            trackNo = if (o.isNull("track_no")) null else o.optInt("track_no"),
                        )
                    )
                }
                store.putCatalog(rows)
                done += rows.size
                if (rows.size < PAGE) break
                if (done >= total && total > 0) break
                Thread.sleep(PAUSE_MS)
            }
            if (!stopRequested) {
                // треки, которых сервер больше не отдаёт, убираем из каталога
                store.pruneCatalog(passStart)
                done = store.catalogCount()
                total = done
                finishedAt = System.currentTimeMillis()
            }
        } catch (e: Exception) {
            error = e.message ?: e.javaClass.simpleName
        } finally {
            running = false
        }
    }

    @Volatile
    private var lastError: String? = null

    private fun fetch(url: String, cookie: String): JSONObject? {
        var conn: HttpURLConnection? = null
        try {
            conn = (URL(url).openConnection() as HttpURLConnection).apply {
                connectTimeout = 15000
                readTimeout = 30000
                setRequestProperty("Accept", "application/json")
                if (cookie.isNotEmpty()) setRequestProperty("Cookie", cookie)
                instanceFollowRedirects = true
            }
            val code = conn.responseCode
            if (code !in 200..299) {
                lastError = "сервер ответил $code на /api/library/bulk"
                return null
            }
            val text = conn.inputStream.use { it.readBytes().toString(Charsets.UTF_8) }
            return JSONObject(text)
        } catch (e: Exception) {
            lastError = e.message ?: e.javaClass.simpleName
            return null
        } finally {
            conn?.disconnect()
        }
    }

    /** Ссылка на поток трека с сервера (для проигрывания того, что ещё не сохранено на телефон). */
    fun streamUrl(serverUrl: String, ref: String): String {
        return serverUrl.trimEnd('/') + "/api/listen/stream?ref=" + URLEncoder.encode(ref, "UTF-8")
    }
}
