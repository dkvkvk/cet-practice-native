package io.github.dkvkvk.verbafolio.ui

import android.content.ComponentName
import android.net.Uri
import android.os.Bundle
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.PlaybackException
import androidx.media3.common.PlaybackParameters
import androidx.media3.common.Player
import androidx.media3.session.MediaController
import androidx.media3.session.SessionToken
import io.github.dkvkvk.verbafolio.data.ListeningService
import io.github.dkvkvk.verbafolio.domain.Paper
import kotlinx.coroutines.delay
import java.io.File
import java.util.Locale

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun ListeningPanel(model: FolioModel, paper: Paper) {
    val context = LocalContext.current
    val track by model.track.collectAsStateWithLifecycle()
    val nodes by model.nodes.collectAsStateWithLifecycle()
    val cached by model.cached.collectAsStateWithLifecycle()
    val jobs by model.library.transfers.collectAsStateWithLifecycle()
    val transfer = jobs[track?.filename]?.takeIf { it.active }?.percent?.div(100f)
    var player by remember { mutableStateOf<MediaController?>(null) }
    var index by remember(paper.header.key, nodes) { mutableIntStateOf(0) }
    var revision by remember { mutableIntStateOf(0) }
    var ready by remember(paper.header.key) { mutableStateOf(false) }
    var playing by remember { mutableStateOf(false) }
    var position by remember { mutableLongStateOf(0L) }
    var length by remember { mutableLongStateOf(0L) }
    var intended by remember(paper.header.key) { mutableStateOf(false) }
    var a by rememberSaveable(paper.header.key) { mutableLongStateOf(-1L) }
    var b by rememberSaveable(paper.header.key) { mutableLongStateOf(-1L) }
    var speed by rememberSaveable { mutableFloatStateOf(1f) }
    var transcript by rememberSaveable(paper.header.key) { mutableStateOf(false) }
    val local = cached
    val candidates = remember(local, nodes) { listOfNotNull(local?.let { Uri.fromFile(File(it)).toString() }) + nodes }
    val source = candidates.getOrNull(index)
    DisposableEffect(context) {
        val connection = MediaController.Builder(context, SessionToken(context, ComponentName(context, ListeningService::class.java))).buildAsync()
        connection.addListener({ player = runCatching { connection.get() }.getOrNull() }, ContextCompat.getMainExecutor(context))
        onDispose { MediaController.releaseFuture(connection) }
    }
    fun loop(controller: MediaController) {
        controller.sendCustomCommand(ListeningService.LOOP, Bundle().apply { putLong("a", a); putLong("b", b) })
    }
    LaunchedEffect(player, source, revision, paper.header.key) {
        val controller = player ?: return@LaunchedEffect
        val url = source ?: return@LaunchedEffect
        val prior = controller.currentMediaItem
        if (prior?.mediaId != paper.header.key || prior.localConfiguration?.uri?.toString() != url || revision > 0) {
            ready = false
            controller.setMediaItem(MediaItem.Builder().setMediaId(paper.header.key).setUri(url)
                .setMediaMetadata(MediaMetadata.Builder().setTitle(paper.header.title).setArtist("素笺研习").build()).build(), position)
            controller.playbackParameters = PlaybackParameters(speed, 1f)
            controller.prepare()
            if (intended) controller.play()
        } else {
            intended = controller.playWhenReady
            ready = controller.playbackState == Player.STATE_READY
        }
        delay(7500)
        if (!ready && controller.currentMediaItem?.mediaId == paper.header.key) index++
    }
    DisposableEffect(player, source, paper.header.key) {
        val controller = player
        val listener = object : Player.Listener {
            override fun onPlaybackStateChanged(playbackState: Int) {
                if (controller?.currentMediaItem?.mediaId != paper.header.key) return
                if (playbackState == Player.STATE_READY) {
                    ready = true
                    loop(controller)
                }
            }
            override fun onPlayerError(error: PlaybackException) {
                if (controller?.currentMediaItem?.mediaId == paper.header.key) { ready = false; index++ }
            }
        }
        controller?.addListener(listener)
        onDispose { controller?.removeListener(listener) }
    }
    LaunchedEffect(player, a, b) { player?.let(::loop) }
    LaunchedEffect(player, paper.header.key) {
        while (true) {
            player?.takeIf { it.currentMediaItem?.mediaId == paper.header.key }?.let {
                playing = it.isPlaying
                if (it.duration > 0) length = it.duration
                if (it.playbackState == Player.STATE_READY) position = it.currentPosition
            }
            delay(175)
        }
    }
    StudyCard {
        Text("听力精听", style = MaterialTheme.typography.titleMedium)
        if (paper.header.audio == null) Text("本套暂无录音。")
        else if (!ready) Text(if (source != null || track == null && nodes.isEmpty()) "正在加载听力…" else "当前网络较慢，可重新加载。")
        val total = length.takeIf { it > 0 } ?: ((track?.duration ?: 0.0) * 1000).toLong()
        if (total > 0) {
            var seek by remember { mutableStateOf<Float?>(null) }
            Slider(seek ?: position.toFloat().coerceIn(0f, total.toFloat()), { seek = it }, valueRange = 0f..total.toFloat(),
                enabled = ready, onValueChangeFinished = { seek?.let { player?.seekTo(it.toLong()) }; seek = null })
            Text("${timer(position)} / ${timer(total)}")
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(7.dp)) {
            Button({
                if (source == null) { index = 0; revision++ }
                intended = !playing
                if (intended) player?.play() else player?.pause()
            }, enabled = paper.header.audio != null && player != null) { Text(if (playing) "暂停" else if (source == null && track != null) "重新加载" else "播放") }
            TextButton({ player?.seekTo((position - 3000).coerceAtLeast(0)) }, enabled = ready) { Text("−3 秒") }
            TextButton({ player?.seekTo((position + 3000).coerceAtMost(total)) }, enabled = ready) { Text("+3 秒") }
            TextButton({ a = position; b = -1 }, enabled = ready) { Text(if (a >= 0) "A ${timer(a)}" else "设 A") }
            TextButton({ b = position }, enabled = ready && a >= 0 && position >= a + 300) { Text(if (b >= 0) "B ${timer(b)}" else "设 B") }
            if (a >= 0) TextButton({ a = -1; b = -1 }) { Text("清除复读") }
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            listOf(.75f, 1f, 1.25f, 1.5f).forEach { value ->
                FilterChip(speed == value, { speed = value; player?.playbackParameters = PlaybackParameters(value, 1f) },
                    { Text(value.toString() + "×") })
            }
            if (cached != null) TextButton({}, enabled = false) { Text("已离线缓存") }
            else if (source != null && track != null) TextButton({ model.cacheAudio() }, enabled = transfer == null) {
                Text(if (transfer == null) "离线缓存本套" else "正在缓存 ${(transfer!! * 100).toInt()}%")
            }
            if (paper.transcript.isNotBlank()) TextButton({ transcript = true }) { Text("听力原文") }
        }
    }
    if (transcript) AlertDialog(onDismissRequest = { transcript = false }, title = { Text("听力原文") },
        text = { androidx.compose.foundation.lazy.LazyColumn(Modifier.heightIn(max = 380.dp)) { item {
            Text(paper.transcript)
        } } }, confirmButton = { TextButton({ transcript = false }) { Text("完成") } })
}

private fun timer(ms: Long) = String.format(Locale.ROOT, "%d:%02d", ms.coerceAtLeast(0) / 60000, ms.coerceAtLeast(0) / 1000 % 60)
