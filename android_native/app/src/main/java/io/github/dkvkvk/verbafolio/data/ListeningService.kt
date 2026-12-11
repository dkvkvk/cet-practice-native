package io.github.dkvkvk.verbafolio.data

import android.app.PendingIntent
import android.content.Intent
import android.os.Bundle
import android.os.Looper
import androidx.annotation.OptIn
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.PlayerMessage
import androidx.media3.exoplayer.SeekParameters
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.session.*
import com.google.common.util.concurrent.Futures
import com.google.common.util.concurrent.ListenableFuture
import io.github.dkvkvk.verbafolio.MainActivity

@OptIn(UnstableApi::class)
class ListeningService : MediaSessionService() {
    private var session: MediaSession? = null
    private var loop: PlayerMessage? = null
    private var bounds: Pair<Long, Long>? = null
    private lateinit var engine: ExoPlayer
    override fun onCreate() {
        super.onCreate()
        val http = DefaultHttpDataSource.Factory().setConnectTimeoutMs(7000).setReadTimeoutMs(7500)
        val sources = DefaultMediaSourceFactory(DefaultDataSource.Factory(this, http))
        engine = ExoPlayer.Builder(this).setMediaSourceFactory(sources).build().apply {
            setAudioAttributes(AudioAttributes.Builder().setUsage(C.USAGE_MEDIA).setContentType(C.AUDIO_CONTENT_TYPE_SPEECH).build(), true)
            setHandleAudioBecomingNoisy(true)
            setSeekParameters(SeekParameters.EXACT)
            addListener(object : Player.Listener {
                override fun onMediaItemTransition(mediaItem: MediaItem?, reason: Int) { clearLoop() }
            })
        }
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        session = MediaSession.Builder(this, engine).setSessionActivity(open).setCallback(object : MediaSession.Callback {
            override fun onConnect(session: MediaSession, controller: MediaSession.ControllerInfo): MediaSession.ConnectionResult =
                if (!controller.isTrusted && controller.packageName != packageName) MediaSession.ConnectionResult.reject()
                else MediaSession.ConnectionResult.AcceptedResultBuilder(session)
                    .setAvailableSessionCommands(MediaSession.ConnectionResult.DEFAULT_SESSION_COMMANDS.buildUpon().add(LOOP).build()).build()
            override fun onCustomCommand(session: MediaSession, controller: MediaSession.ControllerInfo, customCommand: SessionCommand,
                args: Bundle): ListenableFuture<SessionResult> {
                if (customCommand.customAction != LOOP.customAction || controller.packageName != packageName) {
                    return Futures.immediateFuture(SessionResult(SessionResult.RESULT_ERROR_PERMISSION_DENIED))
                }
                val a = args.getLong("a", -1)
                val b = args.getLong("b", -1)
                val next = if (a >= 0 && b - a >= 300 && engine.duration >= b) a to b else null
                if (bounds == next) return Futures.immediateFuture(SessionResult(SessionResult.RESULT_SUCCESS))
                clearLoop()
                if (next != null) {
                    bounds = next
                    loop = engine.createMessage { _, _ -> if (engine.playWhenReady) engine.seekTo(a) }
                        .setLooper(Looper.getMainLooper()).setPosition(b).setDeleteAfterDelivery(false).send()
                    if (engine.currentPosition !in a until b) engine.seekTo(a)
                }
                return Futures.immediateFuture(SessionResult(SessionResult.RESULT_SUCCESS))
            }
        }).build()
    }
    private fun clearLoop() { loop?.cancel(); loop = null; bounds = null }
    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo) = session
    override fun onDestroy() {
        clearLoop()
        session?.release(); session = null
        engine.release()
        super.onDestroy()
    }
    companion object { val LOOP = SessionCommand("io.github.dkvkvk.verbafolio.AB_LOOP", Bundle.EMPTY) }
}
