package com.wibemusic.client

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.IBinder
import android.os.PowerManager

/**
 * Живёт, только пока играет музыка: держит процесс (и локальный сервер) в памяти, показывает уведомление
 * «WibeMusic играет» и включает WakeLock. В простое служба не запущена — 0% CPU и никакой батареи.
 *
 * MediaSession здесь не нужен: звук играет WebView, служба лишь не даёт Android убить процесс при погашенном
 * экране и даёт кнопку «Стоп» в уведомлении.
 */
class OfflineService : Service() {

    private var wakeLock: PowerManager.WakeLock? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                stopPlayback()
                return START_NOT_STICKY
            }
            else -> startPlayback()
        }
        return START_STICKY
    }

    private fun startPlayback() {
        if (wakeLock == null) {
            val power = getSystemService(Context.POWER_SERVICE) as PowerManager
            // только экранное время: PARTIAL держит CPU, но не гасит экран зря
            wakeLock = power.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "wibemusic:playback").apply {
                setReferenceCounted(false)
                acquire(6 * 60 * 60 * 1000L) // предохранитель: 6 часов, дальше система отпустит сама
            }
        }
        startForeground(NOTIFICATION_ID, notification())
    }

    private fun stopPlayback() {
        runCatching { wakeLock?.takeIf { it.isHeld }?.release() }
        wakeLock = null
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun notification(): Notification {
        val open = PendingIntent.getActivity(
            this, 0,
            Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val stop = PendingIntent.getService(
            this, 1, Intent(this, OfflineService::class.java).setAction(ACTION_STOP),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, CHANNEL)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }
        return builder
            .setContentTitle("WibeMusic играет")
            .setContentText("Нажмите, чтобы вернуться в плеер")
            .setSmallIcon(android.R.drawable.ic_media_play)
            .setContentIntent(open)
            .addAction(android.R.drawable.ic_media_pause, "Стоп", stop)
            .setOngoing(true)
            .build()
    }

    override fun onCreate() {
        super.onCreate()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            if (manager.getNotificationChannel(CHANNEL) == null) {
                manager.createNotificationChannel(
                    NotificationChannel(CHANNEL, "Воспроизведение", NotificationManager.IMPORTANCE_LOW).apply {
                        setShowBadge(false)
                        description = "Показывает, что музыка играет, и не даёт системе усыпить приложение"
                    }
                )
            }
        }
    }

    override fun onDestroy() {
        runCatching { wakeLock?.takeIf { it.isHeld }?.release() }
        wakeLock = null
        super.onDestroy()
    }

    companion object {
        private const val CHANNEL = "wibemusic-playback"
        private const val NOTIFICATION_ID = 42
        const val ACTION_STOP = "com.wibemusic.client.STOP"

        fun start(context: Context) {
            val intent = Intent(context, OfflineService::class.java)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) context.startForegroundService(intent)
            else context.startService(intent)
        }

        fun stop(context: Context) {
            context.stopService(Intent(context, OfflineService::class.java))
        }
    }
}
