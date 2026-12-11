package io.github.dkvkvk.verbafolio.ui

import android.graphics.BitmapFactory
import android.text.SpannableString
import android.text.Spanned
import android.text.style.BackgroundColorSpan
import android.view.ActionMode
import android.view.Menu
import android.view.MenuItem
import android.widget.TextView
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import io.github.dkvkvk.verbafolio.data.*
import io.github.dkvkvk.verbafolio.domain.*
import kotlinx.serialization.json.*

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun Workbench(model: FolioModel, expanded: Boolean) {
    val papers by model.papers.collectAsStateWithLifecycle()
    val paper by model.paper.collectAsStateWithLifecycle()
    val exam by model.exam.collectAsStateWithLifecycle()
    val partId by model.part.collectAsStateWithLifecycle()
    val archive by model.archive.collectAsStateWithLifecycle()
    val selectedChoices by model.draftChoices.collectAsStateWithLifecycle()
    val target by model.targetQuestion.collectAsStateWithLifecycle()
    val loading by model.loading.collectAsStateWithLifecycle()
    val transfer by model.transfer.collectAsStateWithLifecycle()
    val openFile = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri -> uri?.let(model::install) }
    var showCatalog by rememberSaveable { mutableStateOf(false) }
    val current = paper
    BackHandler(current != null && !showCatalog) { showCatalog = true }
    if (current == null || showCatalog) {
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(PageSpace), verticalArrangement = Arrangement.spacedBy(9.dp)) {
            item {
                Heading("研习案台", "按套打开，按大题练习")
                ExamPicker(exam, model::selectExam)
            }
            if (papers.isEmpty()) item {
                StudyCard {
                    Text("四六级与考研真题", style = MaterialTheme.typography.titleLarge)
                    Text("首次下载约 28 MiB，安装后可离线作答。")
                    if (transfer != null) LinearProgressIndicator(progress = { transfer ?: 0f }, Modifier.fillMaxWidth())
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button({ model.install() }, enabled = !loading) { Text(if (loading) "正在准备题库…" else "下载真题") }
                        OutlinedButton({ openFile.launch(arrayOf("application/zip", "application/octet-stream")) },
                            enabled = !loading) { Text("选择本地素材") }
                    }
                }
            }
            items(papers, key = { it.key }) { row ->
                OutlinedCard(onClick = { model.open(row); showCatalog = false }, modifier = Modifier.fillMaxWidth()) {
                    Text(row.title, Modifier.padding(16.dp), style = MaterialTheme.typography.titleMedium)
                }
            }
        }
        return
    }
    val part = current.parts.find { it.id == partId } ?: current.parts.first()
    val records = archive.obj("web_records")
    val choices = records.rows("attempts").filter { it.str("paper_key") == current.header.key }
        .sortedBy { it.num("submitted_at") }.associate { it.str("uid") to it.str("chosen") } + selectedChoices
    val drafts = records.rows("compositions").filter { it.str("paper_key") == current.header.key }.associateBy { it.str("uid") }
    val highlights = records.rows("highlights").filter { it.str("paper_key") == current.header.key &&
        (it["deleted"] as? JsonPrimitive)?.booleanOrNull != true }
    var sheet by rememberSaveable(current.header.key, part.id) { mutableStateOf(false) }
    val scores = remember { mutableStateMapOf<String, Boolean>() }
    val grade = scores[current.header.key + ":" + part.id] == true
    val subjective = part.type in listOf("writing", "translation")
    val dual = expanded && part.passages.isNotEmpty() && !subjective
    val tabState = rememberLazyListState()
    LaunchedEffect(part.id) { tabState.animateScrollToItem(current.parts.indexOf(part)) }
    Column(Modifier.fillMaxSize().padding(horizontal = PageSpace), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(Modifier.fillMaxWidth().padding(top = 12.dp), verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween) {
            Text(current.header.title, Modifier.weight(1f), style = MaterialTheme.typography.titleLarge)
            TextButton({ showCatalog = true }) { Text("换卷") }
        }
        LazyRow(state = tabState, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            items(current.parts, key = { it.id }) { section ->
                val done = section.items.count { choices[it.uid].orEmpty().isNotBlank() || (drafts[it.uid]?.num("completed_at") ?: 0.0) > 0 }
                FilterChip(part.id == section.id, { model.choosePart(section.id) }, {
                    Text("${section.title}  ${if (done == section.items.size) "✓" else "$done/${section.items.size}"}")
                })
            }
        }
        if (part.type == "listening") ListeningPanel(model, current)
        if (!dual && part.passages.isNotEmpty()) TextButton({ sheet = true }) { Text("查看原文与选项") }
        if (grade && !subjective) {
            val result = Practice.grade(part.items, choices)
            Text("本大题 ${result.correct} / ${result.total} · ${result.percentage}%", color = MaterialTheme.colorScheme.primary)
        }
        key(current.header.key, part.id) {
            Row(Modifier.weight(1f).fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                if (dual) StudyCard(Modifier.weight(1.15f).fillMaxHeight()) {
                    Column(Modifier.verticalScroll(rememberScrollState())) { PassagePane(part, choices, highlights, model) }
                }
                if (subjective) {
                    Box(Modifier.weight(1f), contentAlignment = Alignment.TopCenter) {
                        Subjective(current.header.key, part, drafts, model)
                    }
                } else {
                    val list = rememberLazyListState()
                    LaunchedEffect(target, part.id) {
                        val index = part.items.indexOfFirst { it.uid == target }
                        if (index >= 0) { list.scrollToItem(index); model.targetQuestion.value = "" }
                    }
                    LazyColumn(Modifier.weight(1f).fillMaxHeight(), state = list, verticalArrangement = Arrangement.spacedBy(8.dp),
                        contentPadding = PaddingValues(bottom = 8.dp)) {
                        items(part.items, key = { it.uid }) { question ->
                            QuestionCard(part, question, choices, grade, model)
                        }
                    }
                }
            }
        }
        Row(Modifier.fillMaxWidth().padding(bottom = 6.dp), horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            val index = current.parts.indexOf(part)
            TextButton({ model.choosePart(current.parts[index - 1].id) }, enabled = index > 0) { Text("← 上一大题") }
            Spacer(Modifier.weight(1f))
            if (!subjective) Button({ scores[current.header.key + ":" + part.id] = true }) { Text("判分") }
            TextButton({ model.choosePart(current.parts[index + 1].id) }, enabled = index + 1 < current.parts.size) { Text("下一大题 →") }
        }
    }
    if (sheet) ModalBottomSheet(onDismissRequest = { sheet = false }) {
        Column(Modifier.fillMaxWidth().heightIn(max = 650.dp).verticalScroll(rememberScrollState()).padding(PageSpace)) {
            PassagePane(part, choices, highlights, model)
        }
    }
}

@Composable
private fun QuestionCard(part: Part, question: Question, choices: Map<String, String>, grade: Boolean, model: FolioModel) {
    StudyCard {
        Text("第 ${question.number} 题", style = MaterialTheme.typography.labelLarge)
        Text(question.stem, style = MaterialTheme.typography.bodyLarge)
        ChoiceGrid(question.options, question.type) { option ->
            val reserved = question.type == "blank" && part.items.any { it.uid != question.uid && choices[it.uid] == option.key }
            val selected = choices[question.uid] == option.key
            val suffix = when { grade && question.answer == option.key -> " ✓"; grade && selected -> " ✗"; else -> "" }
            FilterChip(selected, { model.answer(question, option.key) }, enabled = !reserved,
                modifier = Modifier.fillMaxWidth(), label = {
                    Text(if (question.type == "match") option.key + suffix else "${option.key}. ${option.label}$suffix")
                })
        }
        if (grade && !question.answer.isNullOrBlank()) {
            Text("答案 ${question.answer}", color = MaterialTheme.colorScheme.primary)
            if (question.explanation.isNotBlank()) Text(question.explanation)
        }
    }
}

@Composable
private fun ChoiceGrid(options: List<Option>, type: String, content: @Composable (Option) -> Unit) {
    BoxWithConstraints {
        val columns = when {
            type == "match" -> (maxWidth / 48.dp).toInt().coerceIn(2, 16)
            type == "blank" || options.size >= 6 && options.all { it.label.length <= 22 } -> (maxWidth / 98.dp).toInt().coerceIn(2, 6)
            else -> 1
        }
        Column {
            options.chunked(columns).forEach { row ->
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                    row.forEach { item -> Box(Modifier.weight(1f)) { content(item) } }
                    repeat(columns - row.size) { Spacer(Modifier.weight(1f)) }
                }
            }
        }
    }
}

@Composable
private fun PassagePane(part: Part, choices: Map<String, String>, marks: List<JsonObject>, model: FolioModel) {
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("本篇原文", style = MaterialTheme.typography.titleLarge)
        part.passages.forEach { passage ->
            PassageText(passage, marks, model)
            passage.images.forEach { PaperImage(model, it) }
        }
        val first = part.items.firstOrNull()
        if (first != null && first.type in listOf("blank", "match")) {
            val exclusive = first.type == "blank"
            var current by rememberSaveable(part.id) { mutableStateOf(part.items.firstOrNull { it.uid !in choices }?.uid ?: first.uid) }
            val active = part.items.find { it.uid == current } ?: first
            Text(if (exclusive) "本篇共享词库" else "本篇段落索引", style = MaterialTheme.typography.titleMedium)
            LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                items(part.items, key = { it.uid }) { item ->
                    FilterChip(item.uid == current, { current = item.uid }, { Text("第 ${item.number} 题") })
                }
            }
            ChoiceGrid(active.options, first.type) { option ->
                val used = part.items.filter { choices[it.uid] == option.key }
                val label = option.key + if (exclusive) ". ${option.label}" else ""
                FilterChip(choices[active.uid] == option.key, { model.answer(active, option.key) },
                    enabled = !exclusive || used.none { it.uid != active.uid },
                    modifier = Modifier.fillMaxWidth(), label = { Text(label + if (used.isEmpty()) "" else " · " + used.joinToString(",") { it.number.toString() }) })
            }
        }
    }
}

@Composable
internal fun PassageText(passage: Passage, marks: List<JsonObject>, model: FolioModel, target: String = "passage") {
    val scale by model.scale.collectAsStateWithLifecycle()
    val color = MaterialTheme.colorScheme.onSurface.toArgb()
    var selection by remember(passage) { mutableStateOf<IntRange?>(null) }
    val handleSelection = rememberUpdatedState<(IntRange) -> Unit>({ selection = it })
    val formatted = remember(passage, marks, target) {
        SpannableString(passage.text).apply {
            marks.filter { it.str("target") == target }.sortedBy { it.num("updated_at") }.forEach { row ->
                val start = row.num("start").toInt() - passage.offset
                val end = row.num("end").toInt() - passage.offset
                if (start >= 0 && end <= length && start < end && passage.text.substring(start, end) == row.str("text")) {
                    val shade = when (row.str("color")) { "blue" -> 0x557EA9EA; "green" -> 0x5586BE8B; else -> 0x66EABE59 }
                    setSpan(BackgroundColorSpan(shade), start, end, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                }
            }
        }
    }
    AndroidView(modifier = Modifier.fillMaxWidth(), factory = { context ->
        TextView(context).apply {
            setTextIsSelectable(true)
            setLineSpacing(0f, 1.28f)
            typeface = android.graphics.Typeface.SERIF
            customSelectionActionModeCallback = object : ActionMode.Callback {
                override fun onCreateActionMode(mode: ActionMode, menu: Menu): Boolean {
                    menu.add(0, 71, 0, "查词 / 标注").setShowAsAction(MenuItem.SHOW_AS_ACTION_ALWAYS)
                    return true
                }
                override fun onPrepareActionMode(mode: ActionMode, menu: Menu) = false
                override fun onActionItemClicked(mode: ActionMode, item: MenuItem): Boolean {
                    if (item.itemId != 71) return false
                    val from = selectionStart; val to = selectionEnd
                    if (from >= 0 && to > from) handleSelection.value(from until to)
                    mode.finish()
                    return true
                }
                override fun onDestroyActionMode(mode: ActionMode) = Unit
            }
        }
    }, update = { view ->
        view.setTextColor(color); view.textSize = 17f * scale
        if (view.tag !== formatted) { view.text = formatted; view.tag = formatted }
    })
    selection?.let { range ->
        val quote = passage.text.substring(range)
        val definition = model.lookup(quote.trim())
        var note by remember(range) { mutableStateOf("") }
        AlertDialog(onDismissRequest = { selection = null },
            title = { Text("查词与标注") }, text = {
                Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(quote.take(500))
                    if (definition.isNotBlank()) Text(definition)
                    TextButton({ model.collect(quote.trim(), passage.text.substring((range.first - 90).coerceAtLeast(0),
                        (range.last + 91).coerceAtMost(passage.text.length))); selection = null }) { Text("收入词本") }
                    OutlinedTextField(note, { note = it.take(4000) }, label = { Text("批注") })
                }
            }, confirmButton = {
                Row {
                    listOf("yellow" to "黄", "green" to "绿", "blue" to "蓝").forEach { (colorKey, caption) ->
                        TextButton({ model.annotate(passage, range.first, range.last + 1, colorKey, note, target); selection = null }) { Text(caption) }
                    }
                }
            })
    }
}

@Composable
private fun PaperImage(model: FolioModel, name: String) {
    val bitmap = remember(name) { model.bank.image(name)?.let { BitmapFactory.decodeFile(it.path)?.asImageBitmap() } }
    if (bitmap != null) Image(bitmap, "真题附图", Modifier.fillMaxWidth().aspectRatio(bitmap.width.toFloat() / bitmap.height),
        contentScale = ContentScale.Fit)
}

@Composable
private fun Subjective(paper: String, part: Part, records: Map<String, JsonObject>, model: FolioModel) {
    LazyColumn(Modifier.widthIn(max = 780.dp).fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        items(part.items, key = { it.uid }) { question ->
            val record = records[question.uid]
            var draft by rememberSaveable(paper, question.uid) { mutableStateOf(record?.str("draft").orEmpty()) }
            var checks by rememberSaveable(paper, question.uid) {
                mutableStateOf(record?.items("rubric_checks").orEmpty().mapNotNull { (it as? JsonPrimitive)?.intOrNull }.toIntArray())
            }
            var reference by rememberSaveable(paper, question.uid) { mutableStateOf(false) }
            StudyCard {
                Text("第 ${question.number} 题", style = MaterialTheme.typography.titleLarge)
                Text(question.stem)
                question.images.forEach { PaperImage(model, it) }
                OutlinedTextField(draft, {
                    draft = it
                    model.saveDraft(question, draft, checks.toSet())
                }, label = { Text("我的作答") }, modifier = Modifier.fillMaxWidth(), minLines = 7)
                Text("${Regex("\\S+").findAll(draft).count()} 词 · ${draft.length} 字符")
                listOf("回应题目要求", "表达准确、连贯", "检查拼写和标点").forEachIndexed { index, title ->
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(index in checks, {
                            checks = ((checks.toSet() - index) + if (it) setOf(index) else emptySet()).toIntArray()
                            model.saveDraft(question, draft, checks.toSet())
                        })
                        Text(title)
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button({ model.saveDraft(question, draft, checks.toSet(), true) }, enabled = draft.isNotBlank()) { Text("完成练习") }
                    if (question.explanation.isNotBlank()) TextButton({ reference = !reference }) { Text("参考作答") }
                }
                if (reference) Text(question.explanation)
            }
        }
    }
}
