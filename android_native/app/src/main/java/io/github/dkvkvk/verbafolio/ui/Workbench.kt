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
import android.view.MotionEvent
import android.text.style.ForegroundColorSpan
import android.text.style.UnderlineSpan
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.*
import androidx.compose.foundation.pager.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.*
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.outlined.FavoriteBorder
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.layout.onPlaced
import androidx.compose.ui.layout.positionInParent
import androidx.core.view.doOnLayout
import kotlinx.coroutines.*
import androidx.compose.foundation.Image
import androidx.compose.foundation.BorderStroke
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import io.github.dkvkvk.verbafolio.data.*
import io.github.dkvkvk.verbafolio.domain.*
import kotlinx.serialization.json.*

@Composable
internal fun Workbench(model: FolioModel, expanded: Boolean) {
    val paper by model.paper.collectAsStateWithLifecycle()
    val current = paper
    if (current == null) Catalog(model) else key(current.header.key) { PracticeDesk(model, current, expanded) }
}

@Composable
private fun PracticeDesk(model: FolioModel, paper: Paper, expanded: Boolean) {
    val partId by model.part.collectAsStateWithLifecycle()
    val section = paper.parts.find { it.id == partId } ?: paper.parts.first()
    val archive by model.archive.collectAsStateWithLifecycle()
    val choices by model.draftChoices.collectAsStateWithLifecycle()
    val submitted by model.graded.collectAsStateWithLifecycle()
    val redoUid by model.redoUid.collectAsStateWithLifecycle()
    val target by model.targetQuestion.collectAsStateWithLifecycle()
    val records = archive.obj("web_records")
    val drafts = records.rows("compositions").filter { it.str("paper_key") == paper.header.key }.associateBy { it.str("uid") }
    val highlights = records.rows("highlights").filter { it.str("paper_key") == paper.header.key &&
        it.str("deleted") != "true" && it.str("target") != "transcript" }
    val bookmarks = records.rows("bookmarks").mapTo(mutableSetOf()) { it.str("uid") }
    var directory by rememberSaveable { mutableStateOf(false) }
    var submit by rememberSaveable { mutableStateOf("") }
    var report by rememberSaveable { mutableStateOf(false) }
    var restart by rememberSaveable { mutableStateOf(false) }
    val grade = section.id in submitted && redoUid.isEmpty()
    val subjective = section.type == "writing" || section.type == "translation"
    val objective = paper.parts.filter { part -> part.items.any { it.options.isNotEmpty() } }
    fun done(q: Question) = !choices[q.uid].isNullOrEmpty() || (drafts[q.uid]?.num("completed_at") ?: 0.0) > 0
    fun go(part: Part, uid: String = "") {
        model.redoUid.value = ""
        model.markTarget.value = null
        model.targetQuestion.value = uid
        model.choosePart(part.id)
        directory = false
        report = false
    }
    BackHandler { model.closePaper() }
    Column(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxWidth().padding(horizontal = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(model::closePaper) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "返回") }
            Column(Modifier.weight(1f)) {
                Text(paper.header.title, style = MaterialTheme.typography.labelMedium, maxLines = 1)
                Text(if (redoUid.isEmpty()) section.title else "错题重做", style = MaterialTheme.typography.titleMedium)
            }
            if (redoUid.isEmpty()) {
                TextButton({ directory = true }) { Text("答题卡") }
                TextButton({ if (objective.all { it.id in submitted }) report = true else submit = "all" }) {
                    Text(if (objective.all { it.id in submitted }) "报告" else "交卷")
                }
            }
        }
        if (redoUid.isEmpty()) {
            val tabs = rememberLazyListState()
            LaunchedEffect(section.id) { tabs.scrollToItem(paper.parts.indexOf(section)) }
            LazyRow(Modifier.fillMaxWidth().padding(horizontal = 12.dp), state = tabs,
                horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                items(paper.parts, key = Part::id) { part ->
                    val n = part.items.count(::done)
                    FilterChip(part.id == section.id, { go(part) }, {
                        Text(part.title + if (n == part.items.size) " ✓" else "  $n/${part.items.size}")
                    })
                }
            }
        }
        if (section.type == "listening") ListeningPanel(model, paper)
        key(section.id) {
            if (subjective) {
                Box(Modifier.weight(1f).fillMaxWidth().padding(horizontal = 14.dp), contentAlignment = Alignment.TopCenter) {
                    Subjective(paper.header.key, section, drafts, model)
                }
            } else {
                val prefKey = "question-${paper.header.key}-${section.id}"
                val start = section.items.indexOfFirst { it.uid == target }.takeIf { it >= 0 }
                    ?: model.prefs.getInt(prefKey, 0).coerceIn(section.items.indices)
                val pager = rememberPagerState(initialPage = start) { section.items.size }
                val scope = rememberCoroutineScope()
                fun focus(index: Int) {
                    if (index in section.items.indices && redoUid.isEmpty()) scope.launch { pager.scrollToPage(index) }
                }
                LaunchedEffect(target) {
                    val index = section.items.indexOfFirst { it.uid == target }
                    if (index >= 0) pager.scrollToPage(index)
                    model.targetQuestion.value = ""
                }
                LaunchedEffect(pager.settledPage) {
                    if (redoUid.isEmpty()) model.prefs.edit().putInt(prefKey, pager.settledPage).apply()
                }
                val active = section.items[pager.currentPage]
                SideEffect { model.focusedUid = active.uid }
                val passage: @Composable () -> Unit = {
                    PassagePane(section, highlights, model, active.number) { number ->
                        focus(section.items.indexOfFirst { it.number == number })
                    }
                }
                val card: @Composable () -> Unit = {
                    Column(Modifier.fillMaxSize()) {
                        Row(Modifier.fillMaxWidth().padding(horizontal = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                            if (redoUid.isEmpty()) IconButton({ focus(pager.currentPage - 1) }, enabled = pager.currentPage > 0) {
                                Icon(Icons.AutoMirrored.Filled.KeyboardArrowLeft, "上一题")
                            }
                            Text("第 ${active.number} 题", style = MaterialTheme.typography.titleMedium)
                            if (redoUid.isEmpty()) IconButton({ focus(pager.currentPage + 1) }, enabled = pager.currentPage < section.items.lastIndex) {
                                Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, "下一题")
                            }
                            Spacer(Modifier.weight(1f))
                            val saved = active.uid in bookmarks
                            IconButton({ model.bookmark(active, !saved) }) {
                                Icon(if (saved) Icons.Filled.Favorite else Icons.Outlined.FavoriteBorder, if (saved) "取消收藏" else "收藏本题",
                                    tint = if (saved) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.outline)
                            }
                            if (redoUid.isEmpty()) TextButton({ if (grade) restart = true else submit = "part" }) {
                                Text(if (grade) "重练" else "判分")
                            }
                        }
                        if (grade) {
                            val score = Practice.grade(section.items, choices)
                            Text("本大题答对 ${score.correct} / ${score.total}", Modifier.padding(horizontal = 18.dp),
                                color = MaterialTheme.colorScheme.primary)
                        }
                        HorizontalPager(pager, Modifier.weight(1f).testTag("questions"), userScrollEnabled = redoUid.isEmpty(),
                            verticalAlignment = Alignment.Top, key = { section.items[it].uid }) { page ->
                            QuestionCard(section, section.items[page], choices, grade, redoUid.isNotEmpty(), model)
                        }
                        if (redoUid.isEmpty() && pager.currentPage == section.items.lastIndex) {
                            val next = paper.parts.getOrNull(paper.parts.indexOf(section) + 1)
                            if (next != null) TextButton({ go(next) }, modifier = Modifier.align(Alignment.CenterHorizontally)) {
                                Text("下一大题 · " + next.title)
                            }
                        }
                    }
                }
                Box(Modifier.weight(1f).fillMaxWidth()) {
                    when {
                        section.passages.isEmpty() -> card()
                        expanded -> Row(Modifier.fillMaxSize().padding(12.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                            Surface(Modifier.weight(1.15f).fillMaxHeight(), shape = MaterialTheme.shapes.large) { passage() }
                            Surface(Modifier.weight(1f).fillMaxHeight(), shape = MaterialTheme.shapes.large) { card() }
                        }
                        else -> ReadingSplit(section.id, passage, card)
                    }
                }
            }
        }
    }
    if (directory || report) {
        AnswerSheet(paper, choices, submitted, bookmarks, report, ::done, ::go) { directory = false; report = false }
    }
    if (submit.isNotEmpty()) {
        val all = submit == "all"
        val parts = if (all) objective else listOf(section)
        val missing = parts.sumOf { it.items.count { q -> !done(q) } }
        AlertDialog(onDismissRequest = { submit = "" }, title = { Text(if (all) "提交整卷？" else "提交本大题？") },
            text = { Text((if (missing > 0) "还有 $missing 道客观题未答。" else "") + "提交后显示答案与解析，写作和翻译单独自评。") },
            confirmButton = { TextButton({
                model.submit(parts.mapTo(mutableSetOf(), Part::id))
                submit = ""
                report = all
            }) { Text("确认提交") } },
            dismissButton = { TextButton({ submit = "" }) { Text("继续作答") } })
    }
    if (restart) AlertDialog(onDismissRequest = { restart = false }, title = { Text("重新练习本大题？") },
        text = { Text("本轮选项将清空，已提交的记录会保留。") },
        confirmButton = { TextButton({ model.restart(section); go(section, section.items.first().uid); restart = false }) { Text("重新练习") } },
        dismissButton = { TextButton({ restart = false }) { Text("取消") } })
}

@Composable
private fun ReadingSplit(id: String, passage: @Composable () -> Unit, card: @Composable () -> Unit) {
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val height = maxHeight
        val pixels = constraints.maxHeight.coerceAtLeast(1).toFloat()
        val minimum = (82.dp / height).coerceIn(.12f, .4f)
        var fraction by rememberSaveable(id) { mutableFloatStateOf(.46f) }
        Column(Modifier.fillMaxSize()) {
            Box(Modifier.weight(1f)) { passage() }
            Surface(Modifier.fillMaxWidth().height(height * fraction.coerceIn(minimum, .86f)),
                shape = RoundedCornerShape(topStart = 22.dp, topEnd = 22.dp), shadowElevation = 8.dp) {
                Column {
                    Box(Modifier.fillMaxWidth().height(32.dp).testTag("handle")
                        .draggable(rememberDraggableState { delta -> fraction = (fraction - delta / pixels).coerceIn(minimum, .86f) },
                            Orientation.Vertical)
                        .clickable(onClickLabel = "切换答题卡高度") {
                            fraction = when { fraction < .36f -> .46f; fraction < .7f -> .80f; else -> minimum }
                        }, contentAlignment = Alignment.Center) {
                        Surface(Modifier.size(46.dp, 5.dp), color = MaterialTheme.colorScheme.outline, shape = RoundedCornerShape(4.dp)) {}
                    }
                    card()
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
private fun AnswerSheet(paper: Paper, choices: Map<String, String>, graded: Set<String>, bookmarks: Set<String>,
                        report: Boolean, done: (Question) -> Boolean, go: (Part, String) -> Unit, close: () -> Unit) {
    ModalBottomSheet(onDismissRequest = close, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)) {
        LazyColumn(Modifier.fillMaxWidth().padding(horizontal = 20.dp), contentPadding = PaddingValues(bottom = 22.dp)) {
            item {
                val score = Practice.grade(paper.parts.flatMap(Part::items), choices)
                Heading(if (report) "整卷报告" else "答题卡", if (report) "客观题答对 ${score.correct} / ${score.total} · ${score.percentage}%"
                    else "已答 ${paper.parts.sumOf { it.items.count(done) }} 题 · 点题号跳转")
            }
            items(paper.parts, key = Part::id) { part ->
                Text(part.title, Modifier.padding(top = 12.dp), style = MaterialTheme.typography.titleMedium)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    part.items.forEach { q ->
                        val result = when {
                            !done(q) -> ""
                            part.id !in graded || q.options.isEmpty() -> " ·"
                            choices[q.uid] == q.answer -> " ✓"
                            else -> " ×"
                        }
                        FilterChip(done(q), { go(part, q.uid) }, { Text((if (q.uid in bookmarks) "★ " else "") + q.number + result) })
                    }
                }
            }
        }
    }
}

@Composable
private fun QuestionCard(part: Part, question: Question, choices: Map<String, String>, grade: Boolean, redo: Boolean, model: FolioModel) {
    var retried by rememberSaveable(question.uid, redo) { mutableStateOf("") }
    val reveal = grade || retried.isNotEmpty()
    val scroll = rememberScrollState()
    LaunchedEffect(reveal) { if (reveal) scroll.scrollTo(0) }
    Column(Modifier.fillMaxSize().verticalScroll(scroll).padding(horizontal = 16.dp).padding(bottom = 16.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Text(question.stem, style = MaterialTheme.typography.bodyLarge)
        if (reveal && !question.answer.isNullOrBlank()) {
            val chosen = if (redo) retried else choices[question.uid]
            Text("你的答案 ${chosen.orEmpty().ifBlank { "未答" }}  ·  正确答案 ${question.answer}", color = MaterialTheme.colorScheme.primary)
            if (question.explanation.isNotBlank()) Text(question.explanation)
            if (redo) Button(model::closePaper) { Text("返回复习") }
        } else if (question.type == "blank") Text("共享词库 · 再点已选词可取消", style = MaterialTheme.typography.labelMedium)
        ChoiceGrid(question.options, question.type) { option ->
            val assigned = if (!redo && question.type == "blank") part.items.firstOrNull {
                it.uid != question.uid && choices[it.uid] == option.key
            } else null
            val selected = (if (redo) retried else choices[question.uid]) == option.key
            val suffix = when {
                reveal && question.answer == option.key -> " ✓"
                reveal && selected -> " ✗"
                assigned != null -> " · " + assigned.number
                else -> ""
            }
            val correct = reveal && question.answer == option.key
            val missed = reveal && selected && !correct
            val colors = MaterialTheme.colorScheme
            val background = when {
                correct -> colors.secondaryContainer
                missed -> colors.errorContainer
                selected -> colors.primary
                assigned != null -> colors.surfaceVariant
                else -> colors.surface
            }
            val foreground = when {
                correct -> colors.onSecondaryContainer
                missed -> colors.onErrorContainer
                selected -> colors.onPrimary
                assigned != null -> colors.onSurfaceVariant
                else -> colors.onSurface
            }
            val compact = question.type == "match" || question.type == "blank"
            Surface(selected = selected, onClick = {
                if (redo) {
                    retried = option.key
                    model.redo(question, option.key)
                } else model.answer(question, option.key)
            }, enabled = !reveal && assigned == null,
                modifier = Modifier.fillMaxWidth().fillMaxHeight().testTag("option-${question.number}-${option.key}"),
                shape = MaterialTheme.shapes.medium, color = background, contentColor = foreground,
                border = BorderStroke(1.dp, if (selected || correct) colors.primary else colors.outlineVariant)) {
                Box(Modifier.defaultMinSize(minHeight = 44.dp).padding(horizontal = if (compact) 6.dp else 12.dp,
                    vertical = if (compact) 6.dp else 11.dp), contentAlignment = if (compact) Alignment.Center else Alignment.CenterStart) {
                    Text(if (question.type == "match") option.key + suffix else "${option.key}. ${option.label}$suffix",
                        style = if (compact) MaterialTheme.typography.bodyMedium else MaterialTheme.typography.bodyLarge,
                        fontWeight = if (selected || correct || assigned != null) FontWeight.SemiBold else FontWeight.Normal,
                        textAlign = if (compact) TextAlign.Center else TextAlign.Start)
                }
            }
        }
    }
}

@Composable
private fun ChoiceGrid(options: List<Option>, type: String, content: @Composable (Option) -> Unit) {
    BoxWithConstraints {
        val columns = when {
            type == "match" -> (maxWidth / 48.dp).toInt().coerceIn(2, 16)
            type == "blank" || options.size >= 6 && options.all { it.label.length <= 22 } -> (maxWidth / 114.dp).toInt().coerceIn(2, 5)
            else -> 1
        }
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            options.chunked(columns).forEach { row ->
                Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                    row.forEach { item -> Box(Modifier.weight(1f)) { content(item) } }
                    repeat(columns - row.size) { Spacer(Modifier.weight(1f)) }
                }
            }
        }
    }
}

@Composable
private fun PassagePane(part: Part, marks: List<JsonObject>, model: FolioModel, number: Int, pick: (Int) -> Unit) {
    val paper by model.paper.collectAsStateWithLifecycle()
    val key = "scroll-" + paper?.header?.key + "-" + part.id
    val scroll = rememberScrollState(model.prefs.getInt(key, 0))
    val target by model.markTarget.collectAsStateWithLifecycle()
    LaunchedEffect(scroll, key) {
        snapshotFlow { scroll.value }.collect { model.prefs.edit().putInt(key, it).apply() }
    }
    Column(Modifier.fillMaxSize().verticalScroll(scroll).padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        part.passages.forEach { passage ->
            val explicit = target != null
            val blank = remember(passage, part.type, number) {
                if (part.type != "cloze") null else numberedBlank.findAll(passage.text)
                    .firstOrNull { it.groupValues[1].toInt() == number }?.range?.first
            }
            val destination = target?.minus(passage.offset) ?: blank
            val scope = rememberCoroutineScope()
            PassageText(passage, marks, model, if (part.type == "cloze") number else null, pick, destination) { top ->
                if (explicit) model.markTarget.value = null
                scope.launch {
                    val height = scroll.viewportSize
                    if (explicit || top !in scroll.value..(scroll.value + height * 4 / 5)) {
                        scroll.scrollTo((top - height / 3).coerceAtLeast(0))
                    }
                }
            }
            passage.images.forEach { PaperImage(model, it) }
        }
    }
}

private val numberedBlank = Regex("""_+\s*\((\d{1,3})\)\s*_+""")

@Composable
internal fun PassageText(passage: Passage, marks: List<JsonObject>, model: FolioModel,
                         number: Int?, pick: (Int) -> Unit, destination: Int?, target: String = "passage",
                         locate: (Int) -> Unit) {
    val currentPick = rememberUpdatedState(pick)
    val currentLocate = rememberUpdatedState(locate)
    val accent = MaterialTheme.colorScheme.primary.toArgb()
    val blanks = remember(passage, number != null) {
        if (number == null) emptyList() else numberedBlank.findAll(passage.text).map { it.range to it.groupValues[1].toInt() }.toList()
    }
    var edited by remember(passage) { mutableStateOf<JsonObject?>(null) }
    val currentMarks = rememberUpdatedState(marks)
    val scale by model.scale.collectAsStateWithLifecycle()
    val color = MaterialTheme.colorScheme.onSurface.toArgb()
    var selection by remember(passage) { mutableStateOf<IntRange?>(null) }
    val handleSelection = rememberUpdatedState<(IntRange) -> Unit>({ selection = it })
    val formatted = remember(passage, marks, target, number, accent) {
        SpannableString(passage.text).apply {
            blanks.forEach { (range, n) ->
                setSpan(UnderlineSpan(), range.first, range.last + 1, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                setSpan(ForegroundColorSpan(accent), range.first, range.last + 1, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                if (n == number) setSpan(BackgroundColorSpan(0x66EABE59), range.first, range.last + 1, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            }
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
    val yOffset = remember { IntArray(1) }
    val lastLocated = remember(passage) { intArrayOf(-1) }
    AndroidView(modifier = Modifier.fillMaxWidth().testTag("passage").onPlaced {
        yOffset[0] = it.positionInParent().y.toInt()
    }, factory = { context ->
        TextView(context).apply {
            setTextIsSelectable(true)
            setOnTouchListener { view, event ->
                if (event.actionMasked == MotionEvent.ACTION_UP && event.eventTime - event.downTime < 240 && !hasSelection()) {
                    val at = (view as TextView).getOffsetForPosition(event.x, event.y)
                    blanks.firstOrNull { at in it.first }?.let { view.performClick(); currentPick.value(it.second) }
                    currentMarks.value.firstOrNull { mark ->
                        at + passage.offset in mark.num("start").toInt() until mark.num("end").toInt()
                    }?.let { edited = it }
                }
                false
            }
            setLineSpacing(0f, 1.28f)
            typeface = android.graphics.Typeface.SERIF
            customSelectionActionModeCallback = object : ActionMode.Callback {
                override fun onCreateActionMode(mode: ActionMode, menu: Menu): Boolean {
                    menu.add(0, 71, 0, "查词 / 标注").setShowAsAction(MenuItem.SHOW_AS_ACTION_IF_ROOM)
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
        if (destination != null && destination in passage.text.indices && lastLocated[0] != destination) {
            lastLocated[0] = destination
            view.doOnLayout {
                view.post {
                    view.layout?.let { layout -> currentLocate.value(yOffset[0] + layout.getLineTop(layout.getLineForOffset(destination))) }
                }
            }
        }
    })
    edited?.let { row ->
        var note by remember(row) { mutableStateOf(row.str("note")) }
        AlertDialog(onDismissRequest = { edited = null }, title = { Text("编辑摘抄") }, text = {
            Column {
                Text(row.str("text").take(160))
                OutlinedTextField(note, { note = it.take(4000) }, label = { Text("批注") })
                Text("选择颜色保存", style = MaterialTheme.typography.labelSmall)
                Row {
                    listOf("yellow" to "黄", "blue" to "蓝", "green" to "绿").forEach { (color, label) ->
                        TextButton({ model.editMark(row, note, color, false); edited = null }) { Text(label) }
                    }
                }
            }
        }, confirmButton = { TextButton({ model.editMark(row, note, row.str("color"), false); edited = null }) { Text("保存") } },
            dismissButton = { TextButton({ model.editMark(row, note, row.str("color"), true); edited = null }) { Text("删除标注") } })
    }
    selection?.let { range ->
        val quote = passage.text.substring(range)
        val definition by produceState<String?>(null, quote) { value = model.lookup(quote.trim()).meaning }
        val speak = rememberPronounce(model)
        var note by remember(range) { mutableStateOf("") }
        AlertDialog(onDismissRequest = { selection = null },
            title = { Text("查词与标注") }, text = {
                Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(quote.take(500))
                    Text(definition?.ifBlank { "本地暂无释义，收入词本后可补充。" } ?: "查找本地词书…")
                    Row {
                        if (quote.length <= 160) TextButton({ speak(quote.trim()) }) { Text("发音") }
                        TextButton({ model.collect(quote.trim(), passage.text.substring((range.first - 90).coerceAtLeast(0),
                            (range.last + 91).coerceAtMost(passage.text.length))); selection = null },
                            enabled = quote.length <= 160) { Text("收入词本") }
                    }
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
internal fun PaperImage(model: FolioModel, name: String, load: () -> Unit = model::retryImages) {
    val revision by model.imageRevision.collectAsStateWithLifecycle()
    val bitmap by produceState<androidx.compose.ui.graphics.ImageBitmap?>(null, name, revision) {
        value = withContext(Dispatchers.IO) {
            model.repository.figure(name)?.let { BitmapFactory.decodeFile(it.path)?.asImageBitmap() }
        }
    }
    if (bitmap == null) TextButton(load) { Text("加载题图") }
    val image = bitmap ?: return
    var enlarge by rememberSaveable(name) { mutableStateOf(false) }
    Image(image, "真题附图", Modifier.fillMaxWidth().aspectRatio(image.width.toFloat() / image.height)
        .clickable(onClickLabel = "放大题图") { enlarge = true }, contentScale = ContentScale.Fit)
    if (enlarge) Dialog(onDismissRequest = { enlarge = false }, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        var zoom by remember { mutableFloatStateOf(1f) }
        var pan by remember { mutableStateOf(Offset.Zero) }
        fun reset() { pan = Offset.Zero; zoom = 1f }
        Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.surface) {
            Column(Modifier.fillMaxSize().safeDrawingPadding()) {
                BoxWithConstraints(Modifier.weight(1f).fillMaxWidth().clipToBounds()) {
                    val width = constraints.maxWidth.toFloat()
                    val height = constraints.maxHeight.toFloat()
                    val fit = minOf(width / image.width, height / image.height)
                    val transform = rememberTransformableState { factor, delta, _ ->
                        zoom = (zoom * factor).coerceIn(1f, 6f)
                        val x = ((image.width * fit * zoom - width) / 2).coerceAtLeast(0f)
                        val y = ((image.height * fit * zoom - height) / 2).coerceAtLeast(0f)
                        pan = Offset((pan.x + delta.x).coerceIn(-x, x), (pan.y + delta.y).coerceIn(-y, y))
                    }
                    Image(image, "放大的真题附图", Modifier.fillMaxSize()
                        .pointerInput(Unit) { detectTapGestures(onDoubleTap = { if (zoom > 1f) reset() else zoom = 2.5f }) }
                        .transformable(transform)
                        .graphicsLayer { scaleX = zoom; scaleY = zoom; translationX = pan.x; translationY = pan.y },
                        contentScale = ContentScale.Fit)
                }
                Row(Modifier.fillMaxWidth().padding(12.dp), verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween) {
                    TextButton({ if (zoom > 1f) reset() else zoom = 2.5f }) { Text(if (zoom > 1f) "还原" else "放大") }
                    Text("双指缩放 · 拖动查看", style = MaterialTheme.typography.labelMedium)
                    TextButton({ enlarge = false }) { Text("关闭") }
                }
            }
        }
    }
}

@Composable
private fun Subjective(paper: String, part: Part, records: Map<String, JsonObject>, model: FolioModel) {
    val state = rememberLazyListState()
    val target by model.targetQuestion.collectAsStateWithLifecycle()
    LaunchedEffect(target) {
        val index = part.items.indexOfFirst { it.uid == target }
        if (index >= 0) state.scrollToItem(index)
        model.targetQuestion.value = ""
    }
    LazyColumn(Modifier.widthIn(max = 780.dp).fillMaxWidth(), state = state, verticalArrangement = Arrangement.spacedBy(10.dp)) {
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
                }, label = { Text("我的作答") }, modifier = Modifier.fillMaxWidth().testTag("draft"), minLines = 7)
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
