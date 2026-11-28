package com.wibemusic.client.providers

import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

/**
 * Общие штуки «своих» источников на телефоне: один GET со браузерным UA и таймаутами, разбор длительности,
 * нормализация названий.
 *
 * Зачем это в APK, а не только в Hub: телефон должен уметь искать музыку сам, без ПК. Логика повторяет Hub
 * (`hub/app/providers/hitmoz.py`, `muzofond.py`), но разбор тут на регулярках: тянуть в APK парсер HTML
 * ради десятка полей незачем.
 */
data class Found(
    val ref: String,
    val provider: String,
    val artist: String,
    val title: String,
    val album: String?,
    val durationS: Int?,
    val downloadUrl: String,
    val pageUrl: String?,
    val coverUrl: String?,
    val bitrateKbps: Int? = null,
)

object Fetch {
    private const val UA =
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) " +
            "Chrome/126.0.0.0 Safari/537.36"

    /** GET страницы как браузер: `Accept-Language: ru` нужен, иначе часть зеркал отвечает заглушкой. */
    fun text(url: String, timeoutMs: Int = 8000, referer: String? = null): String? {
        var conn: HttpURLConnection? = null
        return try {
            conn = (URL(url).openConnection() as HttpURLConnection).apply {
                connectTimeout = timeoutMs
                readTimeout = timeoutMs
                instanceFollowRedirects = true
                setRequestProperty("User-Agent", UA)
                setRequestProperty("Accept", "text/html,application/json;q=0.9,*/*;q=0.8")
                setRequestProperty("Accept-Language", "ru,en;q=0.8")
                if (referer != null) setRequestProperty("Referer", referer)
            }
            if (conn.responseCode !in 200..299) return null
            conn.inputStream.use { it.readBytes().toString(Charsets.UTF_8) }
        } catch (e: Exception) {
            null
        } finally {
            conn?.disconnect()
        }
    }

    fun duration(text: String?): Int? {
        if (text.isNullOrBlank()) return null
        val m = Regex("(\\d{1,2}(?::\\d{2}){1,2})").find(text.trim()) ?: return null
        var total = 0
        for (part in m.groupValues[1].split(":")) total = total * 60 + (part.toIntOrNull() ?: 0)
        return if (total > 0) total else null
    }

    fun unescape(s: String): String = s
        .replace("&quot;", "\"")
        .replace("&amp;", "&")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&#039;", "'")
        .replace("&nbsp;", " ")
        .replace(Regex("\\s+"), " ")
        .trim()

    fun absolute(base: String, path: String?): String? {
        if (path.isNullOrBlank()) return null
        if (path.startsWith("http://") || path.startsWith("https://")) return path
        val root = base.trimEnd('/')
        return if (path.startsWith("/")) root + path else "$root/$path"
    }

    fun uniqueByTitle(items: List<Found>): List<Found> {
        val seen = HashSet<String>()
        return items.filter { seen.add(it.artist.lowercase() + "|" + it.title.lowercase()) }
    }
}

/** ru.hitmox.net и зеркала: серверный HTML, полный mp3 лежит по `/get/music/…`. */
object Hitmox {

    private val DOMAINS = listOf(
        "https://ru.hitmox.net",
        "https://hitmox.net",
        "https://ru.hitmoz.org",
        "https://hitmos.me",
    )

    @Volatile
    private var alive: String? = null

    fun search(query: String, limit: Int = 12): List<Found> {
        val q = query.trim()
        if (q.isEmpty()) return emptyList()
        val encoded = URLEncoder.encode(q, "UTF-8")
        val domains = (listOfNotNull(alive) + DOMAINS).distinct()
        for (domain in domains) {
            val html = Fetch.text("$domain/search?q=$encoded")
            if (html == null || html.length < 500) continue
            alive = domain
            val items = parse(html, domain).take(limit)
            if (items.isNotEmpty()) return items
            if (html.contains("ничего не найдено")) return emptyList()
        }
        return emptyList()
    }

    private fun parse(html: String, domain: String): List<Found> {
        val out = ArrayList<Found>()
        val starts = Regex("class=\"tracks__item").findAll(html).map { it.range.first }.toList()
        for ((i, start) in starts.withIndex()) {
            val end = if (i + 1 < starts.size) starts[i + 1] else minOf(html.length, start + 6000)
            val block = html.substring(start, end)
            val meta = metaJson(block)
            val id = Regex("/song/(\\d+)").find(block)?.groupValues?.get(1)
                ?: Regex("data-musid=\"track-id-(\\d+)\"").find(block)?.groupValues?.get(1)
                ?: continue
            val download = Regex("href=\"(/get/music/[^\"]+)\"").find(block)?.groupValues?.get(1)
                ?: continue
            val title = meta?.optString("title").orEmpty().ifBlank { textOf(block, "track__title") }
            val artist = meta?.optString("artist").orEmpty().ifBlank { textOf(block, "track__desc") }
            if (title.isBlank()) continue
            out.add(
                Found(
                    ref = "hitmox:$id",
                    provider = "hitmox",
                    artist = Fetch.unescape(artist).ifBlank { "Неизвестный исполнитель" },
                    title = Fetch.unescape(title),
                    album = null,
                    durationS = Fetch.duration(Regex("track__fulltime\">([^<]+)<").find(block)?.groupValues?.get(1)),
                    downloadUrl = Fetch.absolute(domain, download) ?: continue,
                    pageUrl = Fetch.absolute(domain, "/song/$id"),
                    coverUrl = Fetch.absolute(domain, meta?.optString("img")?.takeIf { it.isNotBlank() }),
                )
            )
        }
        return out
    }

    private fun metaJson(block: String): JSONObject? = try {
        val raw = Regex("data-musmeta='(\\{[^']+\\})'").find(block)?.groupValues?.get(1)
        if (raw == null) null else JSONObject(raw.replace("\\/", "/"))
    } catch (e: Exception) {
        null
    }

    private fun textOf(block: String, cls: String): String =
        Regex("class=\"$cls\">([^<]*)<").find(block)?.groupValues?.get(1)?.let { Fetch.unescape(it) } ?: ""
}

/** muzofond.fm / muzofond.org: `li.item[data-id]`, аудио — ссылка CDN в `li.play[data-url]`. */
object Muzofond {

    private val DOMAINS = listOf("https://muzofond.fm", "https://muzofond.org")

    @Volatile
    private var alive: String? = null

    fun search(query: String, limit: Int = 12): List<Found> {
        val q = query.trim()
        if (q.isEmpty()) return emptyList()
        val encoded = URLEncoder.encode(q, "UTF-8")
        for (domain in (listOfNotNull(alive) + DOMAINS).distinct()) {
            val html = Fetch.text("$domain/search?q=$encoded")
            if (html == null || html.length < 300) continue
            alive = domain
            val items = parse(html, domain).take(limit)
            if (items.isNotEmpty()) return items
        }
        return emptyList()
    }

    private fun parse(html: String, domain: String): List<Found> {
        val out = ArrayList<Found>()
        val starts = Regex("<li class=\"item\" data-id=").findAll(html).map { it.range.first }.toList()
        for ((i, start) in starts.withIndex()) {
            val end = if (i + 1 < starts.size) starts[i + 1] else minOf(html.length, start + 5000)
            val block = html.substring(start, end)
            val id = Regex("data-id=\"(\\d+)\"").find(block)?.groupValues?.get(1) ?: continue
            val url = Regex("class=\"play\"[^>]*data-url=\"([^\"]+)\"").find(block)?.groupValues?.get(1)
                ?: Regex("data-url=\"([^\"]+)\"").find(block)?.groupValues?.get(1)
                ?: continue
            val title = Fetch.unescape(
                Regex("class=\"track\">([^<]*)<").find(block)?.groupValues?.get(1)
                    ?: Regex("trackLink[^>]*>([^<]+)<").find(block)?.groupValues?.get(1)
                    ?: ""
            )
            if (title.isBlank()) continue
            val artist = Fetch.unescape(
                Regex("class=\"artist\">([^<]*)<").find(block)?.groupValues?.get(1) ?: ""
            ).ifBlank { "Неизвестный исполнитель" }
            val image = Regex("data-img=\"([^\"]+)\"").find(block)?.groupValues?.get(1)
            out.add(
                Found(
                    ref = "muzofond:$id",
                    provider = "muzofond",
                    artist = artist,
                    title = title,
                    album = null,
                    durationS = Regex("data-duration=\"(\\d+)\"").find(block)?.groupValues?.get(1)?.toIntOrNull(),
                    downloadUrl = url,
                    pageUrl = Fetch.absolute(domain, "/track/$id"),
                    coverUrl = Fetch.absolute(domain, image),
                )
            )
        }
        return out
    }
}
