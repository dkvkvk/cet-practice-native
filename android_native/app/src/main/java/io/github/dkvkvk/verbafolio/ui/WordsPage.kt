package io.github.dkvkvk.verbafolio.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import io.github.dkvkvk.verbafolio.data.*
import io.github.dkvkvk.verbafolio.domain.*
import kotlinx.coroutines.*
import kotlinx.serialization.json.*

private val methods = listOf("卡片", "释义", "拼写", "听写")
internal const val DUE = "到期"
internal const val WRONG = "错词"

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun WordsPage(model: FolioModel) {
    val words by model.bookWords.collectAsStateWithLifecycle()
    val title by model.bookTitle.collectAsStateWithLifecycle()
    val id by model.book.collectAsStateWithLifecycle()
    val archive by model.archive.collectAsStateWithLifecycle()
    val request by model.studyRequest.collectAsStateWithLifecycle()
    val loading by model.loadingBook.collectAsStateWithLifecycle()
    val failed by model.bookFailure.collectAsStateWithLifecycle()
    val snapshot = archive.obj("snapshot")
    val saved = snapshot.rows("vocabulary")
    val synced = snapshot.obj("vocab_study").obj("book_progress").obj(id)
    val now by produceState(System.currentTimeMillis() / 1000) {
        while (true) { delay(60000); value = System.currentTimeMillis() / 1000 }
    }
    val due = remember(snapshot, now) { Vocabulary.queue(snapshot, now) }
    val wrong = remember(snapshot) { Vocabulary.mistakes(snapshot) }
    var sheet by rememberSaveable { mutableStateOf("") }
    var mode by rememberSaveable { mutableStateOf(model.prefs.getString("word-mode", "卡片").orEmpty()) }
    var chapter by rememberSaveable(id) { mutableIntStateOf(model.prefs.getInt("chapter-$id", 1)) }
    val count = (words.size + Vocabulary.CHAPTER - 1) / Vocabulary.CHAPTER
    val review = mode == DUE || mode == WRONG
    val chapters = count.coerceAtLeast(1)
    val safeChapter = chapter.coerceIn(1, chapters)
    val cursor = "word-position-$id-$safeChapter"
    var index by rememberSaveable(id, safeChapter, review) { mutableIntStateOf(if (review) 0 else model.prefs.getInt(cursor, 0)) }
    var round by rememberSaveable { mutableIntStateOf(0) }
    val speak = rememberPronounce(model)
    val scroll = rememberScrollState()
    val busy by model.reviewing.collectAsStateWithLifecycle()
    fun change(value: String) {
        if (value in methods) model.prefs.edit().putString("word-mode", value).apply()
        mode = value
        if (value == DUE || value == WRONG) index = 0
        round++
    }
    fun resume() = change(model.prefs.getString("word-mode", "卡片") ?: "卡片")
    fun go(number: Int) {
        chapter = number.coerceIn(1, chapters)
        model.prefs.edit().putInt("chapter-$id", chapter).apply()
        model.chapter(id, chapter)
        sheet = ""
        if (review) resume()
    }
    LaunchedEffect(request) {
        if (request.isNotBlank()) {
            when (request) {
                "继续" -> resume()
                "词本" -> sheet = "词本"
                else -> change(request)
            }
            model.studyRequest.value = ""
        }
    }
    LaunchedEffect(id, synced.num("chapter_at"), count) {
        val remote = synced.num("chapter").toInt()
        if (remote in 1..count) {
            chapter = remote
            model.prefs.edit().putInt("chapter-$id", remote).apply()
        }
    }
    BackHandler(review && sheet.isEmpty()) { resume() }
    val chapterWords = remember(words, safeChapter) { words.drop((safeChapter - 1) * Vocabulary.CHAPTER).take(Vocabulary.CHAPTER) }
    // Hold the queue stable after a rating removes the current word from the live due list.
    val queue by produceState<List<Word>?>(null, mode, round, id) {
        value = when (mode) {
            DUE -> due
            WRONG -> withContext(Dispatchers.IO) {
                val choices = (words + saved.map { it.word() }).associateBy { Practice.wordKey(it.term) }
                val offline = if (wrong.any { it !in choices }) model.assets.localDictionary() else emptyMap()
                wrong.map { choices[it] ?: offline[it] ?: Word(it, "") }
            }
            else -> emptyList()
        }
    }
    val pool = if (review) queue.orEmpty() else chapterWords
    val current = if (review) index else index.coerceIn(0, pool.lastIndex.coerceAtLeast(0))
    val word = pool.getOrNull(current)
    val entry = saved.find { Practice.wordKey(it.str("term")) == word?.let { card -> Practice.wordKey(card.term) } }
    LaunchedEffect(word?.term, mode, safeChapter) { scroll.scrollTo(0) }
    fun next() {
        if (busy) return
        if (!review && current >= pool.lastIndex) {
            sheet = "小结"
            return
        }
        index = current + 1
        if (!review) model.prefs.edit().putInt(cursor, index).apply()
    }
    Column(Modifier.fillMaxSize().imePadding().verticalScroll(scroll).padding(horizontal = 16.dp, vertical = 12.dp),
        horizontalAlignment = Alignment.CenterHorizontally) {
        Column(Modifier.widthIn(max = 660.dp).fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(if (review) if (mode == DUE) "到期复习" else "错词重练" else title,
                        style = MaterialTheme.typography.titleLarge, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(if (review) "本轮 ${pool.size} 词" else "${words.size} 词 · 已掌握 ${synced.items("learned").size}",
                        style = MaterialTheme.typography.bodySmall)
                }
                if (review) TextButton({ resume() }) { Text("返回背词") }
                else {
                    TextButton({ sheet = "章节" }, enabled = count > 0) { Text("第 $safeChapter 章") }
                    TextButton({ sheet = "词书" }) { Text("换词书") }
                }
            }
            if (loading != null) {
                val fraction by model.bookProgress.collectAsStateWithLifecycle()
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("加载${loading?.name.orEmpty()}…", Modifier.weight(1f))
                    TextButton(model::cancelBook) { Text("取消") }
                }
                if (fraction < 0) LinearProgressIndicator(Modifier.fillMaxWidth())
                else LinearProgressIndicator(progress = { fraction }, modifier = Modifier.fillMaxWidth())
            }
            failed?.let { book ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("未能下载${book.name}", Modifier.weight(1f))
                    TextButton({ model.loadBook(book) }) { Text("重试") }
                    TextButton(model::cancelBook) { Text("关闭") }
                }
            }
            if (!review) Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                methods.forEach { item -> FilterChip(mode == item, { if (mode != item) change(item) }, { Text(item) }) }
            }
            when {
                review && queue == null || !review && words.isEmpty() -> LinearProgressIndicator(Modifier.fillMaxWidth())
                word == null -> StudyCard {
                    Text(if (current > 0) "本轮已完成" else if (mode == WRONG) "没有待重练的错词。" else "目前没有到期词卡。")
                    Button({ resume() }) { Text("继续背词") }
                }
                else -> {
                    LinearProgressIndicator(progress = { (current + 1f) / pool.size }, modifier = Modifier.fillMaxWidth())
                    key(id, mode, round, safeChapter, current, word.term) {
                        WordPractice(model, word, entry, words, mode, current + 1, pool.size, speak, ::next)
                    }
                }
            }
            if (!review) {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceEvenly) {
                    TextButton({ change(DUE) }) { Text("到期 ${due.size}") }
                    TextButton({ change(WRONG) }) { Text("错词 ${wrong.size}") }
                    TextButton({ sheet = "词本" }) { Text("个人词本") }
                }
            }
        }
    }
    if (sheet.isNotBlank()) {
        ModalBottomSheet(onDismissRequest = { sheet = "" }, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
            containerColor = MaterialTheme.colorScheme.surface) {
            Column(Modifier.fillMaxWidth().imePadding().padding(horizontal = 18.dp).padding(bottom = 20.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp)) {
                when (sheet) {
                    "词书" -> BookChooser(model) { model.loadBook(it); sheet = "" }
                    "词本" -> WordNotebook(model, saved) { sheet = "" }
                    "章节" -> {
                        Text("选择章节", style = MaterialTheme.typography.titleLarge)
                        val state = rememberLazyListState((safeChapter - 1).coerceAtLeast(0))
                        val learned = synced.items("learned").map { it.jsonPrimitive.content }.toSet()
                        LazyColumn(state = state) {
                            items(count) { i ->
                                val start = i * Vocabulary.CHAPTER
                                val rows = words.subList(start, minOf(start + Vocabulary.CHAPTER, words.size))
                                ListItem(headlineContent = { Text("第 ${i+1} 章") },
                                    supportingContent = { Text(rows.first().term + " — " + rows.last().term) },
                                    trailingContent = { Text("${rows.count { Practice.wordKey(it.term) in learned }} / ${rows.size}") },
                                    modifier = Modifier.clickable { go(i + 1) })
                            }
                        }
                    }
                    "小结" -> {
                        Text("第 $safeChapter 章已完成", style = MaterialTheme.typography.titleLarge)
                        Text("本章练习 ${chapterWords.size} 词，错词会加入复习队列。")
                        if (safeChapter < count) Button({ go(safeChapter + 1) }, Modifier.fillMaxWidth()) { Text("下一章") }
                        OutlinedButton({
                            index = 0; round++
                            model.prefs.edit().putInt(cursor, 0).apply()
                            sheet = ""
                        }, Modifier.fillMaxWidth()) { Text("再练一遍") }
                        TextButton({ sheet = "章节" }) { Text("查看章节进度") }
                    }
                }
            }
        }
    }
}

@Composable
private fun WordPractice(model: FolioModel, word: Word, entry: JsonObject?, words: List<Word>, mode: String,
                         number: Int, count: Int, speak: (String) -> Unit, next: () -> Unit) {
    var typed by rememberSaveable { mutableStateOf("") }
    var revealed by rememberSaveable { mutableStateOf(false) }
    var choice by rememberSaveable { mutableStateOf("") }
    var result by rememberSaveable { mutableStateOf<Boolean?>(null) }
    val busy by model.reviewing.collectAsStateWithLifecycle()
    val focus = LocalFocusManager.current
    val spelling = mode == "拼写" || mode == "听写"
    val diff = remember(typed) { if (spelling) Listening.spelling(word.term, typed) else null }
    val context = entry?.rows("contexts")?.firstOrNull()
    val prompt = word.meaning.ifBlank { "可在个人词本补充释义" }
    fun rate(ok: Boolean) {
        if (result != null || busy) return
        focus.clearFocus()
        result = ok
        model.review(word, ok, typed.length, diff, mode)
    }
    val swipe = if (spelling || mode == "释义" && word.meaning.isNotBlank()) Modifier else
        Modifier.pointerInput(revealed, result, busy) {
            var total = 0f
            detectHorizontalDragGestures(onDragStart = { total = 0f }, onDragEnd = {
                if (kotlin.math.abs(total) > 70.dp.toPx()) {
                    if (result != null && !busy) next()
                    else if (revealed) rate(total > 0) else revealed = true
                }
            }) { _, delta -> total += delta }
        }
    StudyCard(swipe) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text("$number / $count", Modifier.weight(1f), style = MaterialTheme.typography.labelLarge)
            if (!spelling || result != null) {
                if (entry == null) TextButton({ model.collect(word.term) }) { Text("收入词本") }
                else Text("已收录", style = MaterialTheme.typography.labelSmall)
            }
            TextButton({ speak(word.term) }) { Text("听发音") }
        }
        when {
            spelling -> {
                if (mode == "听写") {
                    LaunchedEffect(Unit) { if (result == null) speak(word.term) }
                    Text(if (result == null) "听发音，写单词" else prompt, style = MaterialTheme.typography.titleMedium)
                } else Text(prompt, style = MaterialTheme.typography.titleMedium)
                OutlinedTextField(typed, { if (result == null) typed = it.take(160) },
                    modifier = Modifier.fillMaxWidth(), singleLine = true, readOnly = result != null, label = { Text("输入英文") },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Ascii, autoCorrectEnabled = false, imeAction = ImeAction.Done),
                    keyboardActions = KeyboardActions(onDone = { if (typed.isNotBlank()) rate(diff?.errors == 0) }))
                if (result == null) Button({ rate(diff?.errors == 0) }, enabled = typed.isNotBlank() && !busy,
                    modifier = Modifier.fillMaxWidth()) { Text("核对拼写") }
                else SpellingFeedback(checkNotNull(diff), word.term)
            }
            else -> {
                Text(word.term, style = MaterialTheme.typography.headlineMedium)
                if (word.us.isNotBlank() || word.uk.isNotBlank()) Text("/" + word.us.ifBlank { word.uk } + "/",
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                if (mode == "释义" && word.meaning.isNotBlank() && words.size > 1) {
                    val answers = remember(word, words) {
                        val random = kotlin.random.Random(word.term.hashCode())
                        (listOf(word.meaning) + words.shuffled(random).asSequence().map(Word::meaning)
                            .filter { it.isNotBlank() && it != word.meaning }.distinct().take(3)).shuffled(random)
                    }
                    answers.forEach { option ->
                        val selected = choice == option
                        val correct = result != null && option == word.meaning
                        val background = when {
                            correct -> MaterialTheme.colorScheme.secondaryContainer
                            selected -> MaterialTheme.colorScheme.errorContainer
                            else -> MaterialTheme.colorScheme.background
                        }
                        Surface(onClick = { if (result == null && !busy) { choice = option; rate(option == word.meaning) } },
                            modifier = Modifier.fillMaxWidth(), color = background, shape = MaterialTheme.shapes.medium) {
                            Text((if (correct) "✓ " else if (selected) "✗ " else "") + option,
                                Modifier.padding(horizontal = 12.dp, vertical = 13.dp))
                        }
                    }
                } else if (!revealed) {
                    if (context != null) Text(context.str("sentence"), maxLines = 4, overflow = TextOverflow.Ellipsis)
                    Button({ revealed = true }, modifier = Modifier.fillMaxWidth()) { Text("显示释义") }
                } else {
                    Text(prompt, style = MaterialTheme.typography.titleMedium)
                    if (result == null) {
                        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                            OutlinedButton({ rate(false) }, Modifier.weight(1f), enabled = !busy) { Text("还不熟") }
                            Button({ rate(true) }, Modifier.weight(1f), enabled = !busy) { Text("记得") }
                        }
                        Text("左滑还不熟，右滑记得", style = MaterialTheme.typography.labelSmall)
                    }
                }
            }
        }
        if (result != null) {
            Text(if (result == true) "已掌握，本轮记录已更新" else "已加入错词，10 分钟后再复习",
                color = if (result == true) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.error)
            Button(next, Modifier.fillMaxWidth(), enabled = !busy) { Text(if (number == count) "完成本轮" else "下一词") }
            if (context != null) TextButton({ model.openWrong(context) }) { Text("回到原句") }
        }
    }
}

@Composable
private fun SpellingFeedback(diff: Difference, term: String) {
    val error = MaterialTheme.colorScheme.error
    val primary = MaterialTheme.colorScheme.primary
    Text(buildAnnotatedString {
        diff.edits.forEach { edit ->
            withStyle(SpanStyle(color = if (edit.matches) primary else error)) {
                append(edit.expected.ifEmpty { "[+${edit.actual}]" })
            }
        }
    }, style = MaterialTheme.typography.titleLarge, fontFamily = FontFamily.Monospace)
    if (diff.errors > 0) Text("正确拼写 · $term", style = MaterialTheme.typography.bodyMedium)
}

@Composable
private fun BookChooser(model: FolioModel, select: (Book?) -> Unit) {
    val all by model.library.resources.collectAsStateWithLifecycle()
    Text("选择词书", style = MaterialTheme.typography.titleLarge)
    Text("打开后自动保存，可在离线管理中批量下载。", style = MaterialTheme.typography.bodySmall)
    TextButton({ model.offline.value = true }) { Text("离线管理") }
    LazyColumn {
        item { ListItem(headlineContent = { Text("核心词表") }, trailingContent = { Text("内置") },
            modifier = Modifier.clickable { select(null) }) }
        items(model.assets.books, key = Book::id) { book ->
            val local = all.any { it.id == "book:" + book.id && it.ready }
            ListItem(headlineContent = { Text(book.name) },
                supportingContent = { Text("${book.length} 词") }, trailingContent = { Text(if (local) "已离线" else "打开") },
                modifier = Modifier.clickable { select(book) })
        }
    }
}
