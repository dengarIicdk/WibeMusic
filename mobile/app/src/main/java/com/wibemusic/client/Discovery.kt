package com.wibemusic.client

import android.os.Handler
import android.os.Looper
import org.json.JSONObject
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.NetworkInterface

/**
 * Поиск сервера в домашней сети: нажимать и вводить адрес не нужно.
 *
 * Телефон широковещательно спрашивает `WIBEMUSIC-DISCOVER` на UDP-порт [PORT], Hub отвечает юникотом со своим
 * портом и именем компьютера. Адрес сервера берём из адреса ответа, поэтому всё равно, какой у компьютера IP и
 * сколько у него сетевых карт. Если сеть блокирует broadcast, остаётся ручной ввод адреса.
 */
object Discovery {

    const val PORT = 8099
    private const val MAGIC = "WIBEMUSIC-DISCOVER"

    data class Found(val url: String, val name: String, val version: String)

    /** Ищет серверы [timeoutMs] миллисекунд; колбэки приходят в главном потоке. */
    fun search(timeoutMs: Long = 4000, onFound: (Found) -> Unit, onDone: () -> Unit) {
        val main = Handler(Looper.getMainLooper())
        Thread({
            val found = LinkedHashMap<String, Found>()
            var socket: DatagramSocket? = null
            try {
                socket = DatagramSocket().apply {
                    broadcast = true
                    soTimeout = 300
                }
                val payload = MAGIC.toByteArray()
                val targets = broadcastTargets()
                val deadline = System.currentTimeMillis() + timeoutMs
                var nextSend = 0L
                while (System.currentTimeMillis() < deadline) {
                    val now = System.currentTimeMillis()
                    if (now >= nextSend) {
                        for (address in targets) {
                            runCatching {
                                socket.send(DatagramPacket(payload, payload.size, address, PORT))
                            }
                        }
                        nextSend = now + 500
                    }
                    val buffer = ByteArray(2048)
                    val packet = DatagramPacket(buffer, buffer.size)
                    try {
                        socket.receive(packet)
                    } catch (e: java.net.SocketTimeoutException) {
                        continue
                    }
                    val reply = parse(packet)
                    if (reply != null && !found.containsKey(reply.url)) {
                        found[reply.url] = reply
                        main.post { onFound(reply) }
                    }
                }
            } catch (e: Exception) {
                // нет Wi-Fi, порт занят политикой — просто молчим, пользователь введёт адрес вручную
            } finally {
                runCatching { socket?.close() }
                main.post { onDone() }
            }
        }, "discovery").start()
    }

    private fun parse(packet: DatagramPacket): Found? {
        return try {
            val text = String(packet.data, 0, packet.length, Charsets.US_ASCII)
            val o = JSONObject(text)
            if (o.optString("app") != "wibemusic") return null
            val port = o.optInt("port", 8080)
            val host = packet.address?.hostAddress ?: return null
            // IPv4-адрес ответа и есть адрес сервера; IPv6 записываем в скобках
            val url = if (host.contains(':')) "http://[$host]:$port" else "http://$host:$port"
            Found(url = url, name = o.optString("name", "WibeMusic"), version = o.optString("version", ""))
        } catch (e: Exception) {
            null
        }
    }

    /** Все широковещательные адреса сети плюс общий 255.255.255.255: часть роутеров пропускает только один. */
    private fun broadcastTargets(): List<InetAddress> {
        val out = LinkedHashSet<InetAddress>()
        runCatching {
            for (nic in NetworkInterface.getNetworkInterfaces()) {
                if (!nic.isUp || nic.isLoopback) continue
                for (address in nic.interfaceAddresses) {
                    address.broadcast?.let { out.add(it) }
                }
            }
        }
        runCatching { out.add(InetAddress.getByName("255.255.255.255")) }
        return out.toList()
    }
}
