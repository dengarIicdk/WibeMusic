package com.wibemusic.client

import android.content.Context
import java.io.BufferedOutputStream
import java.io.File
import java.io.FileInputStream
import java.io.OutputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.URLDecoder
import java.util.concurrent.Executors
import kotlin.concurrent.thread

/**
 * Крошечный локальный сервер для автономного режима: отдаёт `offline.html`, список сохранённых треков и сами
 * файлы (с поддержкой Range — иначе перемотка в плеере не работает).
 *
 * Почему свой, а не Python/Ktor: на телефоне нужен минимум — статика + два JSON-эндпоинта + файлы. Это ~6 МБ
 * памяти и ноль зависимостей, а WebView получает обычный `http://127.0.0.1`-адрес, как у сервера.
 */
class LocalServer(private val context: Context, private val store: OfflineStore) {

    @Volatile
    private var socket: ServerSocket? = null

    @Volatile
    var port: Int = 0
        private set

    private val pool = Executors.newFixedThreadPool(4)

    /** Поднять сервер. Возвращает порт; повторный вызов возвращает уже открытый. */
    fun start(): Int {
        socket?.let { return port }
        val server = ServerSocket(0, 16, InetAddress.getByName("127.0.0.1"))
        socket = server
        port = server.localPort
        thread(name = "local-server", isDaemon = true) {
            while (!server.isClosed) {
                val client = try {
                    server.accept()
                } catch (e: Exception) {
                    break
                }
                pool.execute { handle(client) }
            }
        }
        return port
    }

    fun stop() {
        runCatching { socket?.close() }
        socket = null
    }

    private fun handle(client: Socket) {
        client.use { sock ->
            try {
                val input = sock.getInputStream().bufferedReader()
                val requestLine = input.readLine() ?: return
                val parts = requestLine.split(' ')
                if (parts.size < 2) return
                val method = parts[0]
                val target = parts[1]
                var rangeHeader: String? = null
                while (true) {
                    val line = input.readLine() ?: break
                    if (line.isEmpty()) break
                    if (line.lowercase().startsWith("range:")) rangeHeader = line.substringAfter(':').trim()
                }
                val path = target.substringBefore('?')
                val query = queryParams(target)
                val out = BufferedOutputStream(sock.getOutputStream())
                if (method != "GET" && method != "HEAD" && !(method == "POST" && path == "/api/sync")) {
                    writeText(out, 405, "Method Not Allowed", "{}")
                    return
                }
                when {
                    path == "/" || path == "/index.html" -> serveAsset(out, "offline.html", "text/html; charset=utf-8")
                    path == "/healthz" || path == "/api/ping" -> writeText(out, 200, "OK", """{"status":"ok"}""")
                    path == "/api/tracks" -> writeText(out, 200, "OK", tracksJson())
                    path == "/api/state" -> writeText(out, 200, "OK", stateJson())
                    path == "/api/catalog" -> writeText(out, 200, "OK", catalogJson(query["q"] ?: ""))
                    path == "/api/search" -> writeText(out, 200, "OK", searchJson(query["q"] ?: ""))
                    path == "/api/save" -> writeText(out, 200, "OK", saveFound(query))
                    path == "/api/sync" -> writeText(out, 200, "OK", syncAction(query["action"] ?: ""))
                    path.startsWith("/audio/") -> serveFile(out, store.byRef(decode(path.removePrefix("/audio/")))?.file,
                        rangeHeader)
                    path == "/audio" -> serveFile(out, store.byRef(query["ref"] ?: "")?.file, rangeHeader)
                    path.startsWith("/cover/") -> serveCover(out, decode(path.removePrefix("/cover/")))
                    path == "/cover" -> serveCover(out, query["ref"] ?: "")
                    else -> writeText(out, 404, "Not Found", """{"error":"not found"}""")
                }
                out.flush()
            } catch (e: Exception) {
                runCatching { sock.getOutputStream().write("HTTP/1.1 500 Internal Server Error\r\n\r\n".toByteArray()) }
            }
        }
    }

    private fun tracksJson(): String {
        val items = store.all().joinToString(",") { t ->
            buildString {
                append('{')
                append("\"ref\":\"").append(escape(t.ref)).append("\",")
                append("\"artist\":\"").append(escape(t.artist)).append("\",")
                append("\"title\":\"").append(escape(t.title)).append("\",")
                append("\"album\":").append(t.album?.let { "\"${escape(it)}\"" } ?: "null").append(',')
                append("\"duration_s\":").append(t.durationS ?: 0).append(',')
                append("\"size_bytes\":").append(t.sizeBytes).append(',')
                append("\"cover\":").append(if (t.cover != null) "\"/cover/${enc(t.ref)}\"" else "null")
                append('}')
            }
        }
        return """{"tracks":[$items],"bytes":${store.totalBytes()}}"""
    }

    /** Состояние для страницы: адрес сервера, размеры кэша и прогресс выгрузки каталога. */
    private fun stateJson(): String {
        val prefs = context.getSharedPreferences("wibemusic", Context.MODE_PRIVATE)
        val server = prefs.getString("server_url", "") ?: ""
        val device = """{"saved":${store.all().size},"bytes":${store.totalBytes()},"server":"${escape(server)}"}"""
        val catalog = CatalogSync.stateJson(context)
        return """{"device":$device,"sync":$catalog}"""
    }

    /** Поиск по выгруженному каталогу сервера — работает без интернета, но играть трек будет с сервера. */
    private fun catalogJson(query: String): String {
        val prefs = context.getSharedPreferences("wibemusic", Context.MODE_PRIVATE)
        val server = (prefs.getString("server_url", "") ?: "").trimEnd('/')
        val saved = store.all().map { it.ref }.toHashSet()
        val items = store.searchCatalog(query).joinToString(",") { t ->
            buildString {
                append('{')
                append("\"ref\":\"").append(escape(t.ref)).append("\",")
                append("\"artist\":\"").append(escape(t.artist)).append("\",")
                append("\"title\":\"").append(escape(t.title)).append("\",")
                append("\"album\":").append(t.album?.let { "\"${escape(it)}\"" } ?: "null").append(',')
                append("\"duration_s\":").append(t.durationS ?: 0).append(',')
                append("\"album_id\":").append(t.albumId ?: 0).append(',')
                append("\"saved\":").append(saved.contains(t.ref)).append(',')
                append("\"stream\":\"").append(escape(CatalogSync.streamUrl(server, t.ref))).append("\"")
                append('}')
            }
        }
        return """{"total":${store.catalogCount()},"items":[$items]}"""
    }

    /** Поиск на самом телефоне: hitmox + muzofond, без сервера. Ждёт ответа источников (до ~9 с). */
    private fun searchJson(query: String): String {
        val items = NativeSearch.search(query).joinToString(",") { f ->
            buildString {
                append('{')
                append("\"ref\":\"").append(escape(f.ref)).append("\",")
                append("\"provider\":\"").append(escape(f.provider)).append("\",")
                append("\"artist\":\"").append(escape(f.artist)).append("\",")
                append("\"title\":\"").append(escape(f.title)).append("\",")
                append("\"album\":").append(f.album?.let { "\"${escape(it)}\"" } ?: "null").append(',')
                append("\"duration_s\":").append(f.durationS ?: 0).append(',')
                append("\"url\":\"").append(escape(f.downloadUrl)).append("\",")
                append("\"page\":\"").append(escape(f.pageUrl ?: "")).append("\",")
                append("\"cover\":").append(f.coverUrl?.let { "\"${escape(it)}\"" } ?: "null")
                append('}')
            }
        }
        return """{"items":[$items]}"""
    }

    /** Сохранить найденный трек на телефон: качаем в фоне, страница потом обновит список. */
    private fun saveFound(q: Map<String, String>): String {
        val url = q["url"] ?: return """{"ok":false,"error":"нет url"}"""
        val ref = q["ref"] ?: "phone:${System.currentTimeMillis()}"
        val found = com.wibemusic.client.providers.Found(
            ref = ref,
            provider = q["provider"] ?: "phone",
            artist = q["artist"] ?: "Неизвестный исполнитель",
            title = q["title"] ?: "Без названия",
            album = q["album"],
            durationS = q["duration_s"]?.toIntOrNull(),
            downloadUrl = url,
            pageUrl = q["page"],
            coverUrl = q["cover"],
        )
        NativeDownload.save(context, found) { _, _ -> }
        return """{"ok":true,"ref":"${escape(ref)}"}"""
    }

    /** Старт/стоп выгрузки каталога из интерфейса и из уведомления. */
    private fun syncAction(action: String): String {
        val prefs = context.getSharedPreferences("wibemusic", Context.MODE_PRIVATE)
        val server = (prefs.getString("server_url", "") ?: "").trimEnd('/')
        when (action) {
            "start" -> if (server.isNotEmpty()) SyncService.start(context, server)
            "stop" -> SyncService.stop(context)
        }
        return CatalogSync.stateJson(context)
    }

    private fun serveAsset(out: OutputStream, name: String, type: String) {
        val bytes = context.assets.open(name).use { it.readBytes() }
        writeHead(out, 200, "OK", type, bytes.size.toLong(), null, null)
        out.write(bytes)
    }

    private fun serveCover(out: OutputStream, ref: String) {
        val file = store.byRef(ref)?.cover
        serveFile(out, file, null)
    }

    /** Файл с Range: 206 и нужный кусок, иначе 200 целиком. Перемотка в `<audio>` работает только так. */
    private fun serveFile(out: OutputStream, path: String?, range: String?) {
        val file = path?.let { File(it) }
        if (file == null || !file.isFile) {
            writeText(out, 404, "Not Found", """{"error":"no file"}""")
            return
        }
        val total = file.length()
        val type = mimeOf(file.name)
        val parsed = parseRange(range, total)
        if (parsed == null) {
            writeHead(out, 200, "OK", type, total, null, total)
            FileInputStream(file).use { it.copyTo(out, 64 * 1024) }
            return
        }
        val (from, to) = parsed
        writeHead(out, 206, "Partial Content", type, to - from + 1, "bytes $from-$to/$total", total)
        FileInputStream(file).use { input ->
            input.skip(from)
            var left = to - from + 1
            val buffer = ByteArray(64 * 1024)
            while (left > 0) {
                val read = input.read(buffer, 0, minOf(buffer.size.toLong(), left).toInt())
                if (read <= 0) break
                out.write(buffer, 0, read)
                left -= read
            }
        }
    }

    private fun writeHead(
        out: OutputStream, code: Int, message: String, type: String, length: Long,
        contentRange: String?, total: Long?,
    ) {
        val head = buildString {
            append("HTTP/1.1 ").append(code).append(' ').append(message).append("\r\n")
            append("Content-Type: ").append(type).append("\r\n")
            append("Content-Length: ").append(length).append("\r\n")
            append("Accept-Ranges: bytes\r\n")
            if (contentRange != null) append("Content-Range: ").append(contentRange).append("\r\n")
            append("Cache-Control: no-store\r\n")
            append("Connection: close\r\n\r\n")
        }
        out.write(head.toByteArray())
    }

    private fun writeText(out: OutputStream, code: Int, message: String, body: String) {
        val bytes = body.toByteArray()
        writeHead(out, code, message, "application/json; charset=utf-8", bytes.size.toLong(), null, null)
        out.write(bytes)
    }

    /** `bytes=100-`, `bytes=0-99`, `bytes=-500`; null — отдавать целиком. */
    private fun parseRange(header: String?, total: Long): Pair<Long, Long>? {
        if (header == null || !header.startsWith("bytes=") || total <= 0) return null
        val spec = header.removePrefix("bytes=").substringBefore(',')
        val dash = spec.indexOf('-')
        if (dash < 0) return null
        val startText = spec.substring(0, dash).trim()
        val endText = spec.substring(dash + 1).trim()
        return try {
            if (startText.isEmpty()) {
                val suffix = endText.toLong().coerceAtMost(total)
                (total - suffix) to (total - 1)
            } else {
                val from = startText.toLong().coerceIn(0, total - 1)
                val to = if (endText.isEmpty()) total - 1 else endText.toLong().coerceIn(from, total - 1)
                from to to
            }
        } catch (e: NumberFormatException) {
            null
        }
    }

    private fun queryParams(target: String): Map<String, String> {
        val q = target.substringAfter('?', "")
        if (q.isEmpty()) return emptyMap()
        return q.split('&').mapNotNull { pair ->
            val i = pair.indexOf('=')
            if (i <= 0) null else decode(pair.substring(0, i)) to decode(pair.substring(i + 1))
        }.toMap()
    }

    private fun decode(value: String): String = try {
        URLDecoder.decode(value, "UTF-8")
    } catch (e: Exception) {
        value
    }

    private fun enc(value: String): String =
        java.net.URLEncoder.encode(value, "UTF-8").replace("+", "%20")

    private fun escape(value: String): String = value
        .replace("\\", "\\\\").replace("\"", "\\\"").replace("\n", " ").replace("\r", " ")

    private fun mimeOf(name: String): String = when (name.substringAfterLast('.', "").lowercase()) {
        "mp3" -> "audio/mpeg"
        "m4a", "aac", "mp4" -> "audio/mp4"
        "flac" -> "audio/flac"
        "ogg", "opus" -> "audio/ogg"
        "wav" -> "audio/wav"
        "jpg", "jpeg" -> "image/jpeg"
        "png" -> "image/png"
        "webp" -> "image/webp"
        else -> "application/octet-stream"
    }
}
