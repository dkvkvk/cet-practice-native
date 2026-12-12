package io.github.dkvkvk.verbafolio.data

import android.content.ComponentName
import android.content.Context
import android.net.Uri
import android.os.Bundle
import androidx.core.content.ContextCompat
import androidx.media3.common.*
import androidx.media3.session.MediaController
import androidx.media3.session.SessionToken
import com.google.common.util.concurrent.ListenableFuture
import io.github.dkvkvk.verbafolio.domain.PaperHeader
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import java.io.File

data class Playback(
    val ready: Boolean = false,
    val playing: Boolean = false,
    val pending: Boolean = false,
    val failed: Boolean = false,
    val position: Long = 0,
    val duration: Long = 0,
    val speed: Float = 1f,
    val a: Long = -1,
    val b: Long = -1
)

/** One connection per open paper. Rotation, lock screen controls and the practice sheet share it. */
class ListeningSession(private val context: Context, private val scope: CoroutineScope) {
    private val prefs = context.getSharedPreferences("folio", Context.MODE_PRIVATE)
    private var future: ListenableFuture<MediaController>? = null
    private var controller: MediaController? = null
    private var guard: Job? = null
    private var clock: Job? = null
    private var header: PaperHeader? = null
    private var sources = emptyList<String>()
    private var index = 0
    private var attempt = 0
    private var local: String? = null
    private var listener: Player.Listener? = null
    val state = MutableStateFlow(Playback())
    private var current: Playback
        get() = state.value
        set(value) { state.value = value }

    fun attach(paper: PaperHeader, track: Track, nodes: List<String>, cached: String?) {
        val file = cached?.let { Uri.fromFile(File(it)).toString() }
        if (header?.key == paper.key && sources.filterNot { it.startsWith("file:") }.toSet() == nodes.toSet()) {
            if (local == file) return
            if (file != null && !current.failed && current.ready) {
                // A completed download must not interrupt a healthy stream.
                sources = sources.toMutableList().apply { add(index + 1, file) }
                local = file
                return
            }
        }
        val same = header?.key == paper.key
        val prior = if (same) current else null
        close()
        header = paper
        local = file
        val preferred = prefs.getString("audio-host", null)
        val ordered = nodes.sortedBy { if (Uri.parse(it).host == preferred) 0 else 1 }
        // A custom directory is always tried before any remembered public mirror.
        val custom = prefs.getString("audio-base", "").orEmpty()
        sources = (listOfNotNull(file) + nodes.filter { custom.isNotBlank() && it.startsWith(custom.trimEnd('/') + "/") } + ordered).distinct()
        val duration = (track.duration * 1000).toLong()
        val position = prefs.getLong("listen-" + paper.key, 0).takeIf { it in 0 until duration - 1000 } ?: 0
        current = Playback(position = prior?.position ?: position, duration = duration,
            speed = prefs.getFloat("audio-speed", 1f), a = prior?.a ?: -1, b = prior?.b ?: -1,
            pending = prior?.let { it.playing || it.pending } == true)
        connect()
    }

    private fun connect() {
        if (header == null || sources.isEmpty()) { fail(); return }
        val connection = runCatching {
            MediaController.Builder(context, SessionToken(context, ComponentName(context, ListeningService::class.java)))
                .setListener(object : MediaController.Listener {
                    override fun onDisconnected(controller: MediaController) {
                        if (this@ListeningSession.controller === controller) { disconnect(); fail() }
                    }
                }).buildAsync()
        }.getOrElse { fail(); return }
        future = connection
        guard = scope.launch { delay(7500); if (controller == null) { disconnect(); fail() } }
        connection.addListener({
            if (future === connection) {
                guard?.cancel()
                val player = runCatching { connection.get() }.getOrNull()
                if (player == null) { disconnect(); fail() }
                else { controller = player; start() }
            }
        }, ContextCompat.getMainExecutor(context))
    }

    private fun start() {
        val player = controller ?: return
        val paper = header ?: return
        val number = ++attempt
        listener?.let(player::removeListener)
        guard?.cancel()
        val url = sources.getOrNull(index)
        if (url == null) { player.pause(); player.stop(); fail(); return }
        current = current.copy(ready = false, playing = false, failed = false)
        fun next() {
            if (number != attempt) return
            attempt++
            index++
            scope.launch { yield(); if (attempt == number + 1) start() }
        }
        fun timeout() {
            guard?.cancel()
            guard = scope.launch { delay(8000); if (!current.ready) next() }
        }
        val events = object : Player.Listener {
            override fun onPlaybackStateChanged(playbackState: Int) {
                if (number != attempt || player.currentMediaItem?.mediaId != paper.key) return
                when (playbackState) {
                    Player.STATE_IDLE -> Unit
                    Player.STATE_READY -> {
                        guard?.cancel()
                        current = current.copy(ready = true, pending = false, playing = player.isPlaying,
                            duration = player.duration.takeIf { it > 0 } ?: current.duration)
                        loop()
                    }
                    Player.STATE_BUFFERING -> {
                        current = current.copy(ready = false, pending = player.playWhenReady)
                        timeout()
                    }
                    Player.STATE_ENDED -> {
                        current = current.copy(playing = false, pending = false, position = 0)
                        persist()
                    }
                }
            }
            override fun onIsPlayingChanged(isPlaying: Boolean) {
                if (number != attempt) return
                current = current.copy(playing = isPlaying)
                if (isPlaying && url.startsWith("https:")) prefs.edit().putString("audio-host", Uri.parse(url).host).apply()
                if (!isPlaying) persist()
            }
            override fun onPlayerError(error: PlaybackException) {
                if (number != attempt) return
                current = current.copy(pending = current.pending || player.playWhenReady)
                next()
            }
        }
        listener = events
        val wanted = current.pending
        player.pause()
        player.setMediaItem(MediaItem.Builder().setMediaId(paper.key).setUri(url)
            .setMediaMetadata(MediaMetadata.Builder().setTitle(paper.title).setArtist("素笺研习").build()).build(), current.position)
        player.addListener(events)
        player.playbackParameters = PlaybackParameters(current.speed, 1f)
        timeout()
        player.prepare()
        if (wanted) player.play()
        clock?.cancel()
        clock = scope.launch {
            var tick = 0
            while (isActive && number == attempt) {
                if (player.playbackState == Player.STATE_READY) {
                    current = current.copy(position = player.currentPosition.coerceAtLeast(0), playing = player.isPlaying)
                    if (player.isPlaying && ++tick % 25 == 0) persist()
                }
                delay(if (player.isPlaying) 200L else 500L)
            }
        }
    }

    fun toggle() {
        if (current.failed) {
            index = 0
            current = current.copy(failed = false, pending = true)
            if (controller == null) connect() else start()
        } else if (current.playing || current.pending) pause()
        else {
            if (controller?.playbackState == Player.STATE_ENDED) seek(0)
            current = current.copy(pending = !current.ready)
            controller?.play()
        }
    }

    fun pause() {
        controller?.pause()
        current = current.copy(pending = false, playing = false)
        persist()
    }

    fun seek(ms: Long) {
        val pos = ms.coerceIn(0, current.duration)
        if (current.b >= 0 && pos !in current.a until current.b) repeat(-1, -1)
        current = current.copy(position = pos)
        controller?.seekTo(pos)
    }

    fun speed(value: Float) {
        current = current.copy(speed = value)
        controller?.playbackParameters = PlaybackParameters(value, 1f)
        prefs.edit().putFloat("audio-speed", value).apply()
    }

    fun repeat(a: Long, b: Long) {
        current = current.copy(a = a, b = b)
        loop()
    }

    private fun loop() {
        controller?.sendCustomCommand(ListeningService.LOOP, Bundle().apply { putLong("a", current.a); putLong("b", current.b) })
    }

    private fun persist() {
        val paper = header ?: return
        prefs.edit().putLong("listen-" + paper.key, current.position).apply()
    }

    private fun fail() {
        current = current.copy(ready = false, failed = true, pending = false, playing = false)
    }

    private fun disconnect() {
        attempt++
        guard?.cancel()
        clock?.cancel()
        listener?.let { controller?.removeListener(it) }
        listener = null
        controller = null
        val old = future
        future = null
        old?.let(MediaController::releaseFuture)
    }

    fun close() {
        if (header != null) pause()
        disconnect()
        index = 0
        header = null
        sources = emptyList()
        current = Playback()
    }
}
