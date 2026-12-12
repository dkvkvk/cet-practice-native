package io.github.dkvkvk.verbafolio.ui

import android.net.Uri
import android.speech.tts.TextToSpeech
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.exoplayer.ExoPlayer
import kotlinx.coroutines.*
import java.io.File
import java.util.Locale

@Composable
internal fun rememberPronounce(model: FolioModel): (String) -> Unit {
    val context = LocalContext.current.applicationContext
    val scope = rememberCoroutineScope()
    val speaker = remember(context) { Speaker(context, scope, model) }
    DisposableEffect(speaker) { onDispose { speaker.close() } }
    return speaker::speak
}

private class Speaker(
    private val context: android.content.Context,
    private val scope: CoroutineScope,
    private val model: FolioModel
) {
    private var pending: Job? = null
    private var engine: TextToSpeech? = null
    private var available = CompletableDeferred<Boolean>()
    private var media: ExoPlayer? = null
    private var listener: Player.Listener? = null

    fun speak(term: String) {
        if (term.isBlank()) return
        pending?.cancel()
        model.player.pause()
        listener?.let { media?.removeListener(it) }
        media?.stop()
        engine?.stop()
        if (engine == null) {
            engine = runCatching {
                TextToSpeech(context) { status ->
                    scope.launch {
                        val ok = status == TextToSpeech.SUCCESS && (engine?.setLanguage(Locale.US) ?: -1) >= 0
                        available.complete(ok)
                    }
                }
            }.getOrNull()
            if (engine == null) available.complete(false)
        }
        pending = scope.launch {
            val voice = async(Dispatchers.IO) { runCatching { model.assets.pronunciation(term) }.getOrNull() }
            suspend fun fallback(): Boolean {
                val ready = withTimeoutOrNull(1500) { available.await() } == true
                return ready && engine?.speak(term, TextToSpeech.QUEUE_FLUSH, null, term) == TextToSpeech.SUCCESS
            }
            val file = withTimeoutOrNull(850) { voice.await() }
            if (file == null && fallback()) return@launch
            val loaded = file ?: voice.await()
            if (loaded == null) {
                model.messages.tryEmit("暂时无法发音，请在系统语音服务中安装英语语音包。")
                return@launch
            }
            play(loaded) { scope.launch { if (!fallback()) model.messages.tryEmit("暂时无法发音，请稍后再试。") } }
        }
    }

    private fun play(file: File, fallback: () -> Unit) {
        val player = media ?: runCatching { ExoPlayer.Builder(context).build() }
            .getOrElse { fallback(); return }.also { media = it }
        val events = object : Player.Listener {
            override fun onPlayerError(error: PlaybackException) {
                player.removeListener(this)
                file.delete()
                fallback()
            }
        }
        listener = events
        player.addListener(events)
        player.setMediaItem(MediaItem.fromUri(Uri.fromFile(file)))
        player.prepare()
        player.play()
    }

    fun close() {
        pending?.cancel()
        media?.release()
        engine?.shutdown()
        engine = null
    }
}
