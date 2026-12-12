package io.github.dkvkvk.verbafolio.ui

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.work.WorkInfo
import io.github.dkvkvk.verbafolio.data.*
import io.github.dkvkvk.verbafolio.domain.*
import kotlinx.coroutines.launch
import java.util.Locale

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
internal fun ListeningPanel(model: FolioModel, paper: Paper) {
    val track by model.track.collectAsStateWithLifecycle()
    val nodes by model.nodes.collectAsStateWithLifecycle()
    val cached by model.cached.collectAsStateWithLifecycle()
    val resolving by model.resolvingTrack.collectAsStateWithLifecycle()
    val state by model.player.state.collectAsStateWithLifecycle()
    val jobs by model.library.transfers.collectAsStateWithLifecycle()
    val job = jobs[track?.filename]
    val groups by model.cues.collectAsStateWithLifecycle()
    val target by model.markTarget.collectAsStateWithLifecycle()
    var expanded by rememberSaveable(paper.header.key) { mutableStateOf(target != null) }
    var page by rememberSaveable(paper.header.key) { mutableIntStateOf(if (target != null) 2 else 0) }
    LaunchedEffect(paper.header.key, track, nodes, cached) {
        track?.let { model.player.attach(paper.header, it, nodes, cached) }
    }
    val status = when {
        resolving -> "正在准备录音…"
        track == null -> "本套暂无录音"
        state.failed -> "网络较慢，请重试"
        !state.ready -> "正在加载听力…"
        else -> timer(state.position) + " / " + timer(state.duration)
    }
    val cacheTitle = when {
        cached != null -> "已离线"
        job?.active == true -> if (job.percent < 0) "排队中" else "缓存 ${job.percent}%"
        job?.state == WorkInfo.State.FAILED -> "重试缓存"
        job?.state == WorkInfo.State.CANCELLED -> "继续缓存"
        else -> "离线本套"
    }
    @Composable fun controls(full: Boolean) {
        Column(Modifier.fillMaxWidth()) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Button(model.player::toggle, enabled = track != null, contentPadding = PaddingValues(horizontal = 14.dp)) {
                    Text(when {
                        state.failed -> "重试"
                        state.playing || state.pending -> "暂停"
                        else -> "播放"
                    })
                }
                Spacer(Modifier.width(10.dp))
                Text(status, Modifier.weight(1f), style = MaterialTheme.typography.labelMedium)
                if (track != null) TextButton(model::cacheAudio, enabled = cached == null && job?.active != true,
                    contentPadding = PaddingValues(horizontal = 5.dp)) { Text(cacheTitle) }
                if (!full) TextButton({ expanded = true }, contentPadding = PaddingValues(horizontal = 6.dp)) { Text("精听") }
            }
            if (track != null && (full || state.ready)) {
                var seek by remember { mutableStateOf<Float?>(null) }
                val total = state.duration.coerceAtLeast(1).toFloat()
                Slider(seek ?: state.position.toFloat().coerceIn(0f, total), { seek = it },
                    modifier = Modifier.fillMaxWidth().height(if (full) 40.dp else 30.dp),
                    valueRange = 0f..total, enabled = state.ready,
                    onValueChangeFinished = { seek?.let { model.player.seek(it.toLong()) }; seek = null })
                seek?.let { Text("定位至 " + timer(it.toLong()), style = MaterialTheme.typography.labelSmall) }
            }
        }
    }
    Surface(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 4.dp),
        shape = MaterialTheme.shapes.large, color = MaterialTheme.colorScheme.surface) {
        Box(Modifier.padding(horizontal = 10.dp, vertical = 3.dp)) { controls(false) }
    }
    if (!expanded) return
    ModalBottomSheet(
        onDismissRequest = { expanded = false },
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = MaterialTheme.colorScheme.surface
    ) {
        val scroll = rememberScrollState()
        val scope = rememberCoroutineScope()
        Column(Modifier.fillMaxWidth().imePadding().verticalScroll(scroll).padding(horizontal = 18.dp)
            .padding(bottom = 28.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            controls(true)
            if (track != null) {
                FlowRow(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    for (speed in listOf(.75f, 1f, 1.25f, 1.5f)) {
                        FilterChip(state.speed == speed, { model.player.speed(speed) }, { Text("$speed×") })
                    }
                }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                    TextButton({ model.player.seek(state.position - 3000) }, enabled = state.ready) { Text("−3 秒") }
                    TextButton({ model.player.seek(state.position + 3000) }, enabled = state.ready) { Text("+3 秒") }
                    TextButton({ model.player.repeat(state.position, -1) }, enabled = state.ready) {
                        Text(if (state.a < 0) "设 A" else "A " + timer(state.a))
                    }
                    TextButton({ model.player.repeat(state.a, state.position) },
                        enabled = state.ready && state.a >= 0 && state.position >= state.a + 300) {
                        Text(if (state.b < 0) "设 B" else "B " + timer(state.b))
                    }
                    if (state.a >= 0) TextButton({ model.player.repeat(-1, -1) }) { Text("清除复读") }
                }
                if (job?.state == WorkInfo.State.FAILED && cached == null)
                    Text(job.message, style = MaterialTheme.typography.bodySmall)
            }
            HorizontalDivider()
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf("题组定位", "逐句听写", "原文").forEachIndexed { index, title ->
                    FilterChip(page == index, { page = index }, { Text(title) })
                }
            }
            when {
                page == 0 -> {
                    if (groups.isEmpty()) Text("暂无题组时间点，可以在播放时设 A、B 两点复听。")
                    val active = groups.lastOrNull { state.position >= it.millis }
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        groups.forEach { cue ->
                            FilterChip(active == cue, {
                                model.player.repeat(-1, -1)
                                model.player.seek(cue.millis)
                                if (!state.playing && !state.pending) model.player.toggle()
                            }, { Text("第 ${cue.label} 题  ·  " + timer(cue.millis)) }, enabled = state.ready)
                        }
                    }
                }
                paper.transcript.isBlank() -> Text("本套暂未收录听力原文。")
                page == 1 -> Dictation(model, paper)
                else -> {
                    val archive by model.archive.collectAsStateWithLifecycle()
                    val marks = archive.obj("web_records").rows("highlights").filter {
                        it.str("paper_key") == paper.header.key && it.str("target") == "transcript" && it.str("deleted") != "true"
                    }
                    PassageText(Passage(paper.transcript, 0), marks, model, null, {}, target, "transcript") { top ->
                        scope.launch { scroll.scrollTo(top); model.markTarget.value = null }
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Dictation(model: FolioModel, paper: Paper) {
    val lines = remember(paper.header.key) { Listening.lines(paper.transcript) }
    if (lines.isEmpty()) return
    val key = "dictation-" + paper.header.key
    var line by rememberSaveable(key) { mutableIntStateOf(model.prefs.getInt(key, 0).coerceIn(lines.indices)) }
    fun go(index: Int) {
        line = index
        model.prefs.edit().putInt(key, index).apply()
    }
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween) {
        TextButton({ go(line - 1) }, enabled = line > 0) { Text("上一句") }
        Text("第 ${line + 1} / ${lines.size} 句")
        TextButton({ go(line + 1) }, enabled = line < lines.lastIndex) { Text("下一句") }
    }
    key(line) {
        val draft = "$key-$line"
        var input by rememberSaveable { mutableStateOf(model.prefs.getString(draft, "").orEmpty()) }
        var checked by rememberSaveable { mutableStateOf(false) }
        Text("用 A–B 圈定要复听的片段。切句只更换核对文本。", style = MaterialTheme.typography.bodySmall)
        OutlinedTextField(input, {
            input = it.take(1800)
            model.prefs.edit().putString(draft, input).apply()
            checked = false
        }, modifier = Modifier.fillMaxWidth(), minLines = 2, maxLines = 6, label = { Text("写下听到的内容") },
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Ascii, autoCorrectEnabled = false))
        TextButton({ checked = !checked }) { Text(if (checked) "收起原句" else if (input.isBlank()) "查看原句" else "核对听写") }
        if (checked) {
            val diff = remember(input) { Listening.dictation(lines[line], input) }
            Text(lines[line])
            if (input.isNotBlank()) {
                Text("匹配度 ${diff.percent}%", color = MaterialTheme.colorScheme.primary)
                if (diff.missed.isNotEmpty()) {
                    Text("漏写与错写 · 点词收录", style = MaterialTheme.typography.labelMedium)
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        diff.missed.forEach { word ->
                            AssistChip({ model.collect(word, lines[line]) }, { Text("+ $word") })
                        }
                    }
                }
            }
        }
    }
}

private fun timer(ms: Long) = String.format(Locale.ROOT, "%d:%02d", ms.coerceAtLeast(0) / 60000, ms.coerceAtLeast(0) / 1000 % 60)
