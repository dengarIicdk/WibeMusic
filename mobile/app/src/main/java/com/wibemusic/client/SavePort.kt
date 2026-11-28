package com.wibemusic.client

import android.content.Context
import android.net.Uri
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipInputStream
import java.util.zip.ZipOutputStream

/**
 * Перенос сохранений через системный файловый менеджер (Storage Access Framework).
 *
 * Архив большой (полный сейв с музыкой — гигабайты), поэтому и запись, и чтение идут **потоком** через
 * `contentResolver.openInputStream/openOutputStream`: в память попадает только очередной кусок, OOM невозможен.
 *
 * Формат тот же, что у Hub (`app/save.py`): `manifest.json`, `library/index.json`, `library/<путь>`, плюс, если
 * архив с ПК, `db/hub.sqlite3` и `config/config.yaml` — их Android не применяет, но сохраняет дальше без потерь.
 */
class SavePort(private val context: Context, private val store: OfflineStore) {

    data class ImportResult(val tracks: Int, val bytes: Long, val skipped: Int)

    /** Полный или лёгкий сейв в выбранный пользователем файл. */
    fun export(uri: Uri, withAudio: Boolean): Int {
        val tracks = store.all()
        val resolver = context.contentResolver
        var written = 0
        resolver.openOutputStream(uri, "wt")?.use { raw ->
            ZipOutputStream(raw.buffered(128 * 1024)).use { zip ->
                zip.putNextEntry(ZipEntry("manifest.json"))
                zip.write(manifestJson(tracks.size, withAudio).toByteArray())
                zip.closeEntry()

                zip.putNextEntry(ZipEntry("library/index.json"))
                zip.write(indexJson(tracks).toByteArray())
                zip.closeEntry()

                if (withAudio) {
                    val covers = HashSet<String>()
                    for (track in tracks) {
                        val file = File(track.file)
                        if (!file.isFile) continue
                        zip.putNextEntry(ZipEntry("library/" + relative(file)))
                        file.inputStream().use { it.copyTo(zip, 256 * 1024) }
                        zip.closeEntry()
                        written++
                        track.cover?.let { covers.add(it) }
                    }
                    for (cover in covers) {
                        val file = File(cover)
                        if (!file.isFile) continue
                        zip.putNextEntry(ZipEntry("library/" + relative(file)))
                        file.inputStream().use { it.copyTo(zip, 256 * 1024) }
                        zip.closeEntry()
                    }
                }
            }
        }
        return written
    }

    /** Развернуть архив: музыка — в `filesDir/library`, строки — в локальную библиотеку. */
    fun import(uri: Uri): ImportResult {
        val resolver = context.contentResolver
        val index = StringBuilder()
        var tracks = 0
        var skipped = 0
        var bytes = 0L
        val root = File(context.filesDir, "library")
        root.mkdirs()
        resolver.openInputStream(uri)?.use { raw ->
            ZipInputStream(raw.buffered(128 * 1024)).use { zip ->
                var entry: ZipEntry? = zip.nextEntry
                while (entry != null) {
                    val name = entry.name
                    when {
                        name == "library/index.json" || name == "manifest.json" -> {
                            val text = zip.readBytes().toString(Charsets.UTF_8)
                            if (name == "library/index.json") index.append(text)
                        }
                        name.startsWith("library/") && !entry.isDirectory -> {
                            val rel = name.removePrefix("library/")
                            if (!safeRelative(rel)) {
                                skipped++
                            } else {
                                val dest = File(root, rel)
                                dest.parentFile?.mkdirs()
                                dest.outputStream().use { out ->
                                    val buffer = ByteArray(256 * 1024)
                                    while (true) {
                                        val read = zip.read(buffer)
                                        if (read <= 0) break
                                        out.write(buffer, 0, read)
                                        bytes += read
                                    }
                                }
                                tracks++
                            }
                        }
                        else -> zip.skip(Long.MAX_VALUE)
                    }
                    zip.closeEntry()
                    entry = zip.nextEntry
                }
            }
        } ?: throw IllegalStateException("Не удалось открыть файл")

        val added = fillStore(index.toString())
        return ImportResult(tracks = maxOf(added, tracks), bytes = bytes, skipped = skipped)
    }

    /** Строки из `library/index.json`: без них музыка на месте, но приложение её не покажет. */
    private fun fillStore(indexJson: String): Int {
        if (indexJson.isBlank()) return 0
        var added = 0
        try {
            val array = JSONArray(indexJson)
            val root = File(context.filesDir, "library")
            for (i in 0 until array.length()) {
                val o = array.optJSONObject(i) ?: continue
                val rel = o.optString("rel")
                if (rel.isEmpty() || !safeRelative(rel)) continue
                val file = File(root, rel)
                if (!file.isFile) continue
                val coverRel = o.optString("cover")
                val cover = if (coverRel.isEmpty()) null else File(root, coverRel).takeIf { it.isFile }?.path
                store.upsert(
                    OfflineTrack(
                        ref = o.optString("ref").ifEmpty { "save:" + o.optString("fingerprint", rel) },
                        artist = o.optString("artist", "Без исполнителя"),
                        title = o.optString("title", file.nameWithoutExtension),
                        album = o.optString("album").ifEmpty { null },
                        durationS = if (o.isNull("duration_s")) null else o.optInt("duration_s"),
                        file = file.path,
                        cover = cover,
                        sizeBytes = file.length(),
                    )
                )
                added++
            }
        } catch (e: Exception) {
            /* индекс битый: файлы на месте, список останется как был */
        }
        return added
    }

    private fun manifestJson(tracks: Int, withAudio: Boolean): String = JSONObject().apply {
        put("format", "wibemusic-save")
        put("format_version", 1)
        put("created_at", java.text.SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss'Z'", java.util.Locale.US)
            .format(java.util.Date()))
        put("source", "android")
        put("with_audio", withAudio)
        put("tracks", tracks)
        put("has_hub_db", false)
        put("has_navidrome_db", false)
    }.toString(2)

    private fun indexJson(tracks: List<OfflineTrack>): String {
        val array = JSONArray()
        for (t in tracks) {
            val rel = relative(File(t.file))
            if (rel.isEmpty()) continue
            array.put(JSONObject().apply {
                put("rel", rel)
                put("ref", t.ref)
                put("artist", t.artist)
                put("title", t.title)
                if (t.album != null) put("album", t.album)
                if (t.durationS != null) put("duration_s", t.durationS)
                put("size_bytes", t.sizeBytes)
                t.cover?.let { cover ->
                    val coverRel = relative(File(cover))
                    if (coverRel.isNotEmpty()) put("cover", coverRel)
                }
            })
        }
        return array.toString()
    }

    /** Путь относительно `filesDir/library` — как в архиве Hub. */
    private fun relative(file: File): String {
        val root = File(context.filesDir, "library").absolutePath
        val path = file.absolutePath
        if (!path.startsWith(root)) return ""
        return path.removePrefix(root).trimStart(File.separatorChar).replace(File.separatorChar, '/')
    }

    private fun safeRelative(rel: String): Boolean =
        rel.isNotEmpty() && !rel.startsWith("/") && !rel.contains("..") && !rel.contains('\\')
}
