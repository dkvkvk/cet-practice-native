package io.github.dkvkvk.verbafolio.ui

import android.net.Uri
import android.speech.tts.TextToSpeech
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.exoplayer.ExoPlayer
import io.github.dkvkvk.verbafolio.data.*
import io.github.dkvkvk.verbafolio.domain.*
import kotlinx.coroutines.*
import kotlinx.serialization.json.*
import java.util.Locale

@Composable
internal fun WordsPage(model: FolioModel) {
    val words by model.bookWords.collectAsStateWithLifecycle()
    val title by model.bookTitle.collectAsStateWithLifecycle()
    val snapshot by model.archive.collectAsStateWithLifecycle()
    val saved = snapshot.obj("snapshot").rows("vocabulary")
    val catalog = remember { model.assets.books }
    var picker by rememberSaveable { mutableStateOf(false) }
    var mode by rememberSaveable { mutableStateOf("释义") }
    var index by rememberSaveable(title, mode) { mutableIntStateOf(0) }
    var typed by rememberSaveable(title, mode, index) { mutableStateOf("") }
    var submitted by rememberSaveable(title, mode, index) { mutableStateOf(false) }
    var correct by rememberSaveable(title, mode, index) { mutableStateOf(false) }
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var speech by remember { mutableStateOf<TextToSpeech?>(null) }
    var voicePlayer by remember { mutableStateOf<ExoPlayer?>(null) }
    DisposableEffect(context) {
        val tts = TextToSpeech(context) { status ->
            if (status == TextToSpeech.SUCCESS) {
                speech?.language = Locale.US
                speech?.voices?.firstOrNull { it.locale.language == "en" && !it.isNetworkConnectionRequired }?.let { speech?.voice = it }
            }
        }
        speech = tts
        val player = ExoPlayer.Builder(context).build()
        voicePlayer = player
        onDispose { player.release(); tts.shutdown(); speech = null; voicePlayer = null }
    }
    val now = System.currentTimeMillis() / 1000
    val due = saved.filter { it.num("due") <= now }.sortedBy { it.num("due") }
        .map { Word(it.str("term"), it.str("meaning"), it.str("usphone"), it.str("ukphone")) }
    val pool = if (mode == "到期复习") due else words
    var held by remember(mode, title, index) { mutableStateOf<Word?>(null) }
    val word = held ?: pool.getOrNull(index) ?: pool.firstOrNull()
    fun speak(term: String) {
        scope.launch {
            val file = withContext(Dispatchers.IO) { runCatching { model.assets.pronunciation(term) }.getOrNull() }
            val player = voicePlayer
            fun fallback() { speech?.speak(term, TextToSpeech.QUEUE_FLUSH, null, term) }
            if (file != null && player != null) {
                val listener = object : Player.Listener {
                    override fun onPlayerError(error: PlaybackException) { player.removeListener(this); fallback() }
                    override fun onPlaybackStateChanged(playbackState: Int) {
                        if (playbackState == Player.STATE_ENDED) player.removeListener(this)
                    }
                }
                player.addListener(listener)
                player.setMediaItem(MediaItem.fromUri(Uri.fromFile(file)))
                player.prepare(); player.play()
            } else fallback()
        }
    }
    fun submit(result: Boolean, strokes: Int = 0, errors: Int = 0) {
        if (submitted || word == null) return
        held = word
        submitted = true; correct = result
        model.review(word, result, strokes, errors, dueReview = mode == "到期复习")
    }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(PageSpace),
        verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Heading("拾词温故", "$title · ${pool.size} 词")
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton({ picker = true }) { Text("精选词书") }
            TextButton({ model.loadBook(null, personal = true) }) { Text("个人词本") }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            listOf("释义", "拼写", "到期复习").forEach { item -> FilterChip(mode == item, { mode = item }, { Text(item) }) }
        }
        if (word == null) StudyCard { Text(if (mode == "到期复习") "当前没有到期词卡。" else "词书为空。") }
        else StudyCard {
            Text("${index.coerceAtMost(pool.lastIndex) + 1} / ${pool.size}", style = MaterialTheme.typography.labelLarge)
            if (mode == "拼写") {
                Text(word.meaning, style = MaterialTheme.typography.titleLarge)
                TextButton({ speak(word.term) }) { Text("听发音") }
                OutlinedTextField(typed, { if (!submitted) typed = it }, singleLine = true, modifier = Modifier.fillMaxWidth(),
                    label = { Text("输入英文") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Ascii))
                if (submitted) {
                    val errorColor = MaterialTheme.colorScheme.error
                    val correctColor = MaterialTheme.colorScheme.primary
                    Text(buildAnnotatedString {
                        word.term.forEachIndexed { i, expected ->
                            val actual = typed.getOrNull(i)
                            withStyle(SpanStyle(color = if (actual?.lowercaseChar() == expected.lowercaseChar()) correctColor else errorColor)) {
                                append(expected)
                            }
                        }
                        if (typed.length > word.term.length) withStyle(SpanStyle(color = errorColor)) {
                            append("  +" + typed.drop(word.term.length))
                        }
                    }, fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.titleLarge)
                } else Button({
                    val matched = Practice.wordKey(typed) == Practice.wordKey(word.term)
                    val errors = typed.indices.count { typed[it].lowercaseChar() != word.term.getOrNull(it)?.lowercaseChar() }
                    submit(matched, typed.length, errors)
                }, enabled = typed.isNotBlank()) { Text("核对拼写") }
            } else {
                Text(word.term, style = MaterialTheme.typography.headlineMedium)
                Row(horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                    TextButton({ speak(word.term) }) { Text("发音") }
                    TextButton({ model.collect(word.term) }) { Text("收入词本") }
                }
                if (word.us.isNotBlank()) Text(word.us)
                if (mode == "到期复习") {
                    var shown by rememberSaveable(word.term) { mutableStateOf(false) }
                    if (shown) {
                        Text(word.meaning)
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            OutlinedButton({ submit(false) }, enabled = !submitted) { Text("还不熟") }
                            Button({ submit(true) }, enabled = !submitted) { Text("记得") }
                        }
                    } else Button({ shown = true }) { Text("显示释义") }
                } else {
                    val answers = remember(word.term, title) {
                        (listOf(word.meaning) + words.asSequence().filter { it.meaning.isNotBlank() && it.meaning != word.meaning }
                            .map(Word::meaning).distinct().take(3).toList()).shuffled(kotlin.random.Random(word.term.hashCode()))
                    }
                    answers.forEach { option ->
                        OutlinedButton({ submit(option == word.meaning) }, enabled = !submitted, modifier = Modifier.fillMaxWidth()) {
                            Text(option.ifBlank { "暂无释义" })
                        }
                    }
                }
            }
            if (submitted) {
                Text(if (correct) "回答正确" else "正确答案 · ${word.meaning}", color =
                    if (correct) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.error)
                Button({
                    submitted = false; typed = ""; held = null
                    if (mode == "到期复习") index = 0 else index = (index + 1) % pool.size.coerceAtLeast(1)
                }) { Text("下一词") }
            }
        }
    }
    if (picker) AlertDialog(onDismissRequest = { picker = false }, title = { Text("精选词书") }, text = {
        LazyColumn(Modifier.heightIn(max = 480.dp)) {
            item { TextButton({ model.loadBook(null); picker = false }) { Text("核心词表") } }
            items(catalog, key = { it.id }) { row ->
                TextButton({ model.loadBook(row); picker = false }) { Text("${row.name} · ${row.length} 词") }
            }
        }
    }, confirmButton = { TextButton({ picker = false }) { Text("关闭") } })
}
