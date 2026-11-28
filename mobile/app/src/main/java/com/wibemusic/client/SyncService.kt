package com.wibemusic.client

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper

/**
 * Фоновая выгрузка каталога: работает, пока идёт синхронизация, и сама себя выключает, когда всё скачано.
 *
 * Тип `dataSync` — Android разрешает такую службу в фоне и не убивает её, пока экран погашен. Ничего не
 * опрашивает постоянно: одна страница за раз с паузой, поэтому телефон не греется. Кнопка «Стоп» есть и в
 * уведомлении, и в интерфейсе (`/api/sync?action=stop`).
 */
class SyncService : Service() {

    private val main = Handler(Looper.getMainLooper())
    private val tick = object : Runnable {
        override fun run() {
            if (!CatalogSync.running) {
                finish()
                return
            }
            notify(buildNotification())
            main.postDelayed(this, 1000)
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            CatalogSync.stop()
            finish()
            return START_NOT_STICKY
        }
        val serverUrl = intent?.getStringExtra(EXTRA_SERVER)
            ?: prefs().getString(KEY_URL, null)
        if (serverUrl.isNullOrBlank()) {
            finish()
            return START_NOT_STICKY
        }
        startForeground(NOTIFICATION_ID, buildNotification())
        CatalogSync.start(this, serverUrl)
        main.removeCallbacks(tick)
        main.postDelayed(tick, 500)
        return START_STICKY
    }

    private fun finish() {
        main.removeCallbacks(tick)
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun prefs() = getSharedPreferences("wibemusic", Context.MODE_PRIVATE)

    private fun buildNotification(): Notification {
        val open = PendingIntent.getActivity(
            this, 0,
            Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val stop = PendingIntent.getService(
            this, 3, Intent(this, SyncService::class.java).setAction(ACTION_STOP),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val done = CatalogSync.done
        val total = CatalogSync.total
        val text = when {
            CatalogSync.error != null -> "Ошибка: ${CatalogSync.error}"
            total > 0 -> "Треков: $done из $total"
            else -> "Считаю треки на сервере…"
        }
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, CHANNEL)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }
        builder
            .setContentTitle("WibeMusic: библиотека в телефон")
            .setContentText(text)
            .setSmallIcon(android.R.drawable.stat_sys_download)
            .setContentIntent(open)
            .setOngoing(true)
            .addAction(android.R.drawable.ic_menu_close_clear_cancel, "Стоп", stop)
        // прогресс ставится на builder: у Notification такого метода нет
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && total > 0) {
            builder.setProgress(100, (done * 100 / total).coerceIn(0, 100), false)
        }
        return builder.build()
    }

    private fun notify(n: Notification) {
        val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        manager.notify(NOTIFICATION_ID, n)
    }

    override fun onCreate() {
        super.onCreate()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            if (manager.getNotificationChannel(CHANNEL) == null) {
                manager.createNotificationChannel(
                    NotificationChannel(CHANNEL, "Выгрузка библиотеки", NotificationManager.IMPORTANCE_LOW).apply {
                        setShowBadge(false)
                        description = "Переносит список треков сервера на телефон, чтобы библиотека открывалась сразу"
                    }
                )
            }
        }
    }

    override fun onDestroy() {
        main.removeCallbacks(tick)
        super.onDestroy()
    }

    companion object {
        private const val CHANNEL = "wibemusic-sync"
        private const val NOTIFICATION_ID = 43
        private const val KEY_URL = "server_url"
        const val ACTION_STOP = "com.wibemusic.client.STOP_SYNC"
        const val EXTRA_SERVER = "server"

        fun start(context: Context, serverUrl: String) {
            val intent = Intent(context, SyncService::class.java).putExtra(EXTRA_SERVER, serverUrl)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) context.startForegroundService(intent)
            else context.startService(intent)
        }

        fun stop(context: Context) {
            CatalogSync.stop()
            context.stopService(Intent(context, SyncService::class.java))
        }
    }
}
