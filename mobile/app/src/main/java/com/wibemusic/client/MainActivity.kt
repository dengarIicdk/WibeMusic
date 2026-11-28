package com.wibemusic.client

import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.text.TextUtils
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.OnBackPressedCallback
import androidx.appcompat.app.AppCompatActivity
import java.net.HttpURLConnection
import java.net.URL

/**
 * WibeMusic на Android в двух режимах:
 *
 * * **Автономно на телефоне** — музыка, уже сохранённая в `filesDir`, играет без интернета. `LocalServer` отдаёт
 *   страницу и файлы на `127.0.0.1`, никакие сети не опрашиваются вообще (0% CPU в простое).
 * * **Свой сервер** — прежний WebView-клиент вашего Hub (`https://…`). Кнопка «Сохранить на телефон» в плеере
 *   кладёт трек в постоянное хранилище приложения, после чего он доступен и в автономном режиме.
 *
 * Адрес сервера запоминается, последние 4 — в списке «Недавние»; адрес проверяется запросом `/healthz`.
 */
class MainActivity : AppCompatActivity() {

    private val prefs by lazy { getSharedPreferences("wibemusic", Context.MODE_PRIVATE) }
    private var webView: WebView? = null
    private var statusView: TextView? = null
    private var server: LocalServer? = null
    private var store: OfflineStore? = null
    private val main = Handler(Looper.getMainLooper())

    private val backCallback = object : OnBackPressedCallback(false) {
        override fun handleOnBackPressed() {
            val view = webView
            if (view != null && view.canGoBack()) view.goBack() else showStart()
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        onBackPressedDispatcher.addCallback(this, backCallback)
        store = OfflineStore.get(this)
        // Android 13+: без разрешения служба играет, но уведомление о выгрузке библиотеки не покажется
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) != android.content.pm.PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(android.Manifest.permission.POST_NOTIFICATIONS), 90)
        }
        // первый запуск: сразу ищем сервер в сети — вводить адрес руками не надо
        if (savedInstanceState == null && prefs.getString(KEY_URL, null).isNullOrBlank()) {
            showSearch()
        } else {
            showStart()
        }
    }

    override fun onDestroy() {
        server?.stop()
        super.onDestroy()
    }

    // --- стартовый экран: автономно или сервер ----------------------------------------------------

    private fun showStart(error: String? = null) {
        backCallback.isEnabled = false
        webView?.destroy()
        webView = null
        val dp = resources.displayMetrics.density
        fun px(v: Int) = (v * dp).toInt()

        val title = TextView(this).apply {
            text = "WibeMusic"
            setTextColor(Color.WHITE)
            textSize = 28f
            gravity = Gravity.CENTER_HORIZONTAL
        }
        val status = TextView(this).apply {
            text = error ?: "Скачанная музыка играет без интернета. Для поиска новых треков подключитесь к своему серверу."
            setTextColor(if (error == null) 0xFFA8A8A8.toInt() else 0xFFF26B63.toInt())
            textSize = 14f
        }
        statusView = status
        val count = store?.let { it.all().size } ?: 0
        val size = store?.totalBytes() ?: 0L

        val offline = Button(this).apply {
            text = if (count > 0) "Автономно · $count треков (${size / 1024 / 1024} МБ)" else "Автономно на телефоне"
            setTextColor(Color.BLACK)
            setBackgroundColor(0xFF2DD4BF.toInt())
            setOnClickListener { openOffline() }
        }
        // главная кнопка: адрес вводить не надо — сервер сам ответит на поиск в домашней сети
        val find = Button(this).apply {
            text = "Найти мой сервер"
            setTextColor(if (count > 0) 0xFFE6E6E6.toInt() else Color.BLACK)
            setBackgroundColor(if (count > 0) 0xFF1B1B1B.toInt() else 0xFF2DD4BF.toInt())
            setOnClickListener { showSearch() }
        }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(0xFF0B0B0B.toInt())
            setPadding(px(24), px(48), px(24), px(24))
            addView(title, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
            addView(status, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = px(16) })
            addView(find, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = px(28) })
            addView(offline, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = px(12) })
        }
        val saved = prefs.getString(KEY_URL, null)
        if (!saved.isNullOrBlank()) {
            root.addView(TextView(this).apply {
                text = "Недавний сервер: $saved"
                setTextColor(0xFF6E6E6E.toInt())
                textSize = 12f
                setPadding(0, px(20), 0, 0)
                setOnClickListener { connectTo(saved) }
            })
        }
        setContentView(root)
    }

    // --- поиск сервера в сети ---------------------------------------------------------------------------

    /** Ищет Hub по UDP-broadcast и подключается сама, если нашёлся ровно один. */
    private fun showSearch(notice: String? = null) {
        backCallback.isEnabled = false
        webView?.destroy()
        webView = null
        val dp = resources.displayMetrics.density
        fun px(v: Int) = (v * dp).toInt()

        val title = TextView(this).apply {
            text = "WibeMusic"
            setTextColor(Color.WHITE)
            textSize = 28f
            gravity = Gravity.CENTER_HORIZONTAL
        }
        val status = TextView(this).apply {
            text = notice ?: "Ищу сервер в вашей сети — включать на компьютере ничего не нужно, только запущенный WibeMusic."
            setTextColor(if (notice == null) 0xFFA8A8A8.toInt() else 0xFFF26B63.toInt())
            textSize = 14f
        }
        val results = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val again = Button(this).apply {
            text = "Искать ещё раз"
            setTextColor(0xFFE6E6E6.toInt())
            setBackgroundColor(0xFF1B1B1B.toInt())
            setOnClickListener { showSearch() }
        }
        val manual = Button(this).apply {
            text = "Ввести адрес вручную"
            setTextColor(0xFF8A8A8A.toInt())
            setBackgroundColor(Color.TRANSPARENT)
            setOnClickListener { showServerSetup() }
        }
        val offline = Button(this).apply {
            text = "Только скачанное (без сети)"
            setTextColor(0xFF8A8A8A.toInt())
            setBackgroundColor(Color.TRANSPARENT)
            setOnClickListener { openOffline() }
        }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(0xFF0B0B0B.toInt())
            setPadding(px(24), px(48), px(24), px(24))
            addView(title, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
            addView(status, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = px(16) })
            addView(results, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = px(20) })
            addView(again, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = px(20) })
            addView(manual, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = px(8) })
            addView(offline, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        }
        setContentView(root)

        var seen = 0
        Discovery.search(timeoutMs = 4000, onFound = { found ->
            seen++
            status.text = "Нашёл: ${found.name}"
            status.setTextColor(0xFFA8A8A8.toInt())
            results.addView(Button(this).apply {
                text = "Подключиться · ${found.name}"
                setTextColor(Color.BLACK)
                setBackgroundColor(0xFF2DD4BF.toInt())
                setOnClickListener { connectTo(found.url) }
            }, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                topMargin = px(8)
            })
            // единственный сервер в сети — подключаемся сами, без лишнего нажатия
            if (seen == 1) connectTo(found.url)
        }, onDone = {
            if (seen == 0) status.text = "Сервер не найден. Проверьте, что телефон и компьютер в одной Wi-Fi сети, " +
                "и WibeMusic запущен. Либо введите адрес вручную."
        })
    }

    // --- автономный режим --------------------------------------------------------------------------

    private fun openOffline() {
        val local = server ?: LocalServer(this, OfflineStore.get(this)).also { server = it }
        val port = try {
            local.start()
        } catch (e: Exception) {
            showStart("Не удалось запустить локальный сервер: ${e.message}")
            return
        }
        prefs.edit().putString(KEY_MODE, MODE_OFFLINE).apply()
        openWeb("http://127.0.0.1:$port/", header = "офлайн · без интернета", changeAction = { showStart() })
    }

    // --- режим сервера -----------------------------------------------------------------------------

    private fun showServerSetup(error: String? = null, prefill: String? = null) {
        backCallback.isEnabled = false
        webView?.destroy()
        webView = null
        val dp = resources.displayMetrics.density
        fun px(v: Int) = (v * dp).toInt()

        val input = EditText(this).apply {
            hint = "https://music.example.com"
            setText(prefill ?: prefs.getString(KEY_URL, ""))
            setSingleLine(true)
            inputType = InputType.TYPE_TEXT_VARIATION_URI
            setTextColor(Color.WHITE)
            setHintTextColor(0xFF6E6E6E.toInt())
        }
        val status = TextView(this).apply {
            text = error ?: "Адрес сервера WibeMusic. Внешний домен — https://ваш-домен, дома — http://192.168.1.10:8080."
            setTextColor(if (error == null) 0xFFA8A8A8.toInt() else 0xFFF26B63.toInt())
            textSize = 14f
        }
        statusView = status
        val button = Button(this).apply {
            text = "Подключиться"
            setTextColor(Color.BLACK)
            setBackgroundColor(0xFF2DD4BF.toInt())
            setOnClickListener { connectTo(input.text.toString()) }
        }
        val back = Button(this).apply {
            text = "Найти сервер в сети"
            setTextColor(0xFFE6E6E6.toInt())
            setBackgroundColor(0xFF1B1B1B.toInt())
            setOnClickListener { showSearch() }
        }
        val title = TextView(this).apply {
            text = "WibeMusic"
            setTextColor(Color.WHITE)
            textSize = 28f
            gravity = Gravity.CENTER_HORIZONTAL
        }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(0xFF0B0B0B.toInt())
            setPadding(px(24), px(48), px(24), px(24))
            addView(title, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
            addView(status, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = px(16) })
            addView(input, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = px(24) })
            addView(button, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = px(16) })
            addView(back, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = px(12) })
        }
        val recent = recentServers()
        if (recent.isNotEmpty()) {
            root.addView(TextView(this).apply {
                text = "Недавние"
                setTextColor(0xFF6E6E6E.toInt())
                textSize = 13f
                setPadding(0, px(28), 0, px(4))
            })
            for (url in recent) root.addView(serverRow(url))
        }
        setContentView(root)
    }

    private fun serverRow(url: String): View {
        val dp = resources.displayMetrics.density
        fun px(v: Int) = (v * dp).toInt()
        return LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, px(10), 0, px(10))
            addView(TextView(this@MainActivity).apply {
                text = url
                setTextColor(0xFFE6E6E6.toInt())
                textSize = 15f
                setPadding(0, px(8), 0, px(8))
                setOnClickListener { connectTo(url) }
            }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            addView(TextView(this@MainActivity).apply {
                text = "✕"
                setTextColor(0xFF6E6E6E.toInt())
                textSize = 16f
                setPadding(px(16), px(8), px(4), px(8))
                setOnClickListener { forget(url); showServerSetup() }
            })
        }
    }

    private fun connectTo(raw: String) {
        val value = normalize(raw)
        if (value == null) {
            showServerSetup("Адрес должен быть вида https://music.example.com или http://192.168.1.10:8080", raw)
            return
        }
        showServerSetup(null, value)
        statusView?.let {
            it.text = "Проверяю $value…"
            it.setTextColor(0xFFA8A8A8.toInt())
        }
        Thread {
            val error = probe(value)
            main.post {
                if (error == null) {
                    rememberServer(value)
                    prefs.edit().putString(KEY_MODE, MODE_SERVER).apply()
                    // библиотека тянется сама и в фоне: списки на телефоне сразу как на ПК
                    SyncService.start(this, value)
                    openWeb(value, header = value.removePrefix("https://").removePrefix("http://"),
                        changeAction = { showServerSetup(prefill = value) })
                } else {
                    showServerSetup(error, value)
                }
            }
        }.start()
    }

    // --- WebView ------------------------------------------------------------------------------------

    @SuppressLint("SetJavaScriptEnabled")
    private fun openWeb(url: String, header: String, changeAction: () -> Unit) {
        val dp = resources.displayMetrics.density
        fun px(v: Int) = (v * dp).toInt()

        val view = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.databaseEnabled = true
            settings.cacheMode = WebSettings.LOAD_DEFAULT
            settings.mediaPlaybackRequiresUserGesture = false
            setBackgroundColor(0xFF0B0B0B.toInt())
            addJavascriptInterface(NativeBridge(), "WibeMusicNative")
            webChromeClient = WebChromeClient()
            webViewClient = object : WebViewClient() {
                override fun onPageFinished(view: WebView, pageUrl: String?) {
                    backCallback.isEnabled = true
                }

                override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                    if (request.isForMainFrame && !url.startsWith("http://127.0.0.1")) {
                        main.post { showServerSetup("Нет связи с $url (${error.description}). Проверьте, что сервер запущен.", url) }
                    }
                }
            }
        }

        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(0xFF111111.toInt())
            setPadding(px(12), px(4), px(4), px(4))
            addView(TextView(this@MainActivity).apply {
                text = header
                setTextColor(0xFF8A8A8A.toInt())
                textSize = 12f
                isSingleLine = true
                ellipsize = TextUtils.TruncateAt.MIDDLE
            }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            addView(Button(this@MainActivity).apply {
                text = "Сменить"
                textSize = 12f
                setTextColor(0xFF2DD4BF.toInt())
                setBackgroundColor(Color.TRANSPARENT)
                minHeight = 0
                minimumHeight = 0
                setPadding(px(12), px(4), px(12), px(4))
                setOnClickListener { changeAction() }
            })
        }

        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(0xFF0B0B0B.toInt())
            addView(bar, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
            addView(view, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))
        }
        webView = view
        setContentView(root)
        view.loadUrl(url)
    }

    /** Мост для страниц (и Hub, и локальной офлайн-страницы): скачивание в память телефона, служба, .zip. */
    inner class NativeBridge {
        @JavascriptInterface
        fun saveTrack(json: String): String {
            val request = try {
                Downloader.NativeTrackRequest.parse(json)
            } catch (e: Exception) {
                return """{"ok":false,"error":"bad json"}"""
            }
            val serverUrl = prefs.getString(KEY_URL, null)
            if (serverUrl.isNullOrBlank()) return """{"ok":false,"error":"нет сервера"}"""
            val downloader = Downloader(this@MainActivity, OfflineStore.get(this@MainActivity))
            downloader.save(serverUrl, request) { track, error ->
                val text = when {
                    error != null -> "Не удалось сохранить: $error"
                    else -> "Сохранено на телефон: ${track?.title ?: request.title}"
                }
                android.widget.Toast.makeText(this@MainActivity, text, android.widget.Toast.LENGTH_SHORT).show()
            }
            return """{"ok":true}"""
        }

        @JavascriptInterface
        fun setPlaying(playing: Boolean) {
            main.post {
                if (playing) OfflineService.start(this@MainActivity) else OfflineService.stop(this@MainActivity)
            }
        }

        @JavascriptInterface
        fun isOffline(): Boolean = prefs.getString(KEY_MODE, null) == MODE_OFFLINE

        @JavascriptInterface
        fun serverUrl(): String = prefs.getString(KEY_URL, "") ?: ""

        @JavascriptInterface
        fun exportSave(withAudio: Boolean) {
            main.post { pickExport(withAudio) }
        }

        @JavascriptInterface
        fun importSave() {
            main.post { pickImport() }
        }

        /** Выгрузка всей библиотеки сервера в локальный каталог (только метаданные, в фоне). */
        @JavascriptInterface
        fun syncCatalog() {
            val url = prefs.getString(KEY_URL, null)
            if (!url.isNullOrBlank()) main.post { SyncService.start(this@MainActivity, url) }
        }

        @JavascriptInterface
        fun stopSync() {
            main.post { SyncService.stop(this@MainActivity) }
        }

        @JavascriptInterface
        fun catalogState(): String = CatalogSync.stateJson(this@MainActivity)

        @JavascriptInterface
        fun reload() {
            main.post { webView?.reload() }
        }
    }

    // --- Storage Access Framework: .zip потоком ----------------------------------------------------

    private fun pickExport(withAudio: Boolean) {
        val name = "wibemusic-backup-" + java.text.SimpleDateFormat("yyyy-MM-dd", java.util.Locale.US)
            .format(java.util.Date()) + ".zip"
        val intent = Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "application/zip"
            putExtra(Intent.EXTRA_TITLE, name)
        }
        pendingExportAudio = withAudio
        startActivityForResult(intent, REQ_EXPORT)
    }

    private fun pickImport() {
        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "application/zip"
        }
        startActivityForResult(intent, REQ_IMPORT)
    }

    @Deprecated("Storage Access Framework: результат диалога выбора файла")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        val uri: Uri = data?.data ?: return
        if (resultCode != RESULT_OK) return
        val port = SavePort(this, OfflineStore.get(this))
        when (requestCode) {
            REQ_EXPORT -> Thread {
                try {
                    val files = port.export(uri, pendingExportAudio)
                    main.post {
                        android.widget.Toast.makeText(
                            this,
                            if (pendingExportAudio) "Сохранение с музыкой готово (файлов: $files)" else "Лёгкое сохранение готово",
                            android.widget.Toast.LENGTH_LONG,
                        ).show()
                    }
                } catch (e: Exception) {
                    main.post {
                        android.widget.Toast.makeText(this, "Экспорт не удался: ${e.message}", android.widget.Toast.LENGTH_LONG).show()
                    }
                }
            }.start()
            REQ_IMPORT -> Thread {
                try {
                    val result = port.import(uri)
                    main.post {
                        android.widget.Toast.makeText(
                            this,
                            "Импорт готов: треков ${result.tracks}, ${result.bytes / 1024 / 1024} МБ",
                            android.widget.Toast.LENGTH_LONG,
                        ).show()
                        webView?.reload()
                    }
                } catch (e: Exception) {
                    main.post {
                        android.widget.Toast.makeText(this, "Импорт не удался: ${e.message}", android.widget.Toast.LENGTH_LONG).show()
                    }
                }
            }.start()
        }
    }

    private var pendingExportAudio = false

    // --- адрес сервера ------------------------------------------------------------------------------

    private fun normalize(raw: String): String? {
        var value = raw.trim().trimEnd('/')
        if (value.isEmpty() || value.contains(' ')) return null
        if (!value.startsWith("http://") && !value.startsWith("https://")) {
            if (!value.contains('.')) return null
            value = "https://$value"
        }
        val host = value.removePrefix("https://").removePrefix("http://").substringBefore('/')
        return if (host.contains('.')) value else null
    }

    private fun probe(base: String): String? {
        var conn: HttpURLConnection? = null
        return try {
            conn = (URL("$base/healthz").openConnection() as HttpURLConnection).apply {
                connectTimeout = 5000
                readTimeout = 5000
                requestMethod = "GET"
                instanceFollowRedirects = true
            }
            val code = conn.responseCode
            if (code in 200..399) null else "Сервер ответил HTTP $code на /healthz. Проверьте адрес."
        } catch (e: Exception) {
            "Не удалось подключиться: ${e.message ?: e.javaClass.simpleName}"
        } finally {
            conn?.disconnect()
        }
    }

    private fun rememberServer(url: String) {
        prefs.edit().putString(KEY_URL, url).apply()
        val list = recentServers().filterNot { it == url }.toMutableList()
        list.add(0, url)
        prefs.edit().putString(KEY_RECENT, list.take(MAX_RECENT).joinToString("\n")).apply()
    }

    private fun forget(url: String) {
        val list = recentServers().filterNot { it == url }
        prefs.edit().putString(KEY_RECENT, list.joinToString("\n")).apply()
        if (prefs.getString(KEY_URL, null) == url) prefs.edit().remove(KEY_URL).apply()
    }

    private fun recentServers(): List<String> =
        (prefs.getString(KEY_RECENT, "") ?: "").split('\n').filter { it.isNotBlank() }

    companion object {
        private const val KEY_URL = "server_url"
        private const val KEY_RECENT = "server_recent"
        private const val KEY_MODE = "app_mode"
        private const val MODE_SERVER = "server"
        private const val MODE_OFFLINE = "offline"
        private const val MAX_RECENT = 4
        private const val REQ_EXPORT = 501
        private const val REQ_IMPORT = 502
    }
}
