package io.github.dkvkvk.verbafolio.ui

import android.app.Activity
import android.app.DatePickerDialog
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.List
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.material3.adaptive.currentWindowAdaptiveInfo
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import androidx.core.view.WindowCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.window.core.layout.WindowWidthSizeClass
import io.github.dkvkvk.verbafolio.data.*
import io.github.dkvkvk.verbafolio.domain.*
import kotlinx.serialization.json.*
import java.time.LocalDate
import java.time.temporal.ChronoUnit

internal val PageSpace = 18.dp

@Composable
private fun FolioTheme(palette: String, dark: Boolean, content: @Composable () -> Unit) {
    val moss = palette == "moss"
    val light = if (moss) lightColorScheme(primary = Color(0xFF365A47), onPrimary = Color.White,
        background = Color(0xFFF3F4EB), surface = Color(0xFFFDFDF5), onSurface = Color(0xFF19251D),
        onBackground = Color(0xFF19251D), secondaryContainer = Color(0xFFDFEADB), onSecondaryContainer = Color(0xFF244333),
        surfaceVariant = Color(0xFFE6ECDF), outline = Color(0xFF697B70))
    else lightColorScheme(primary = Color(0xFF665332), onPrimary = Color.White,
        background = Color(0xFFF7F1E6), surface = Color(0xFFFFFAF0), onSurface = Color(0xFF2B251B),
        onBackground = Color(0xFF2B251B), secondaryContainer = Color(0xFFF1E3C7), onSecondaryContainer = Color(0xFF463618),
        surfaceVariant = Color(0xFFECE3D3), outline = Color(0xFF7D6C50))
    val night = darkColorScheme(primary = if (moss) Color(0xFFB0CFB7) else Color(0xFFE6CA92), onPrimary = Color(0xFF30291B),
        background = if (moss) Color(0xFF151C17) else Color(0xFF211D17),
        surface = if (moss) Color(0xFF202921) else Color(0xFF2D2720), onSurface = Color(0xFFF3EADB),
        onBackground = Color(0xFFF3EADB), surfaceVariant = if (moss) Color(0xFF29382F) else Color(0xFF3D3528),
        secondaryContainer = if (moss) Color(0xFF314739) else Color(0xFF4D412B),
        onSecondaryContainer = Color(0xFFF3EADB), outline = Color(0xFFAC9C84))
    val defaults = Typography()
    MaterialTheme(colorScheme = if (dark) night else light, typography = defaults.copy(
        headlineMedium = defaults.headlineMedium.copy(fontFamily = FontFamily.Serif),
        titleLarge = defaults.titleLarge.copy(fontFamily = FontFamily.Serif)), content = content)
}

@Composable
fun FolioApp(model: FolioModel) {
    val page by model.page.collectAsStateWithLifecycle()
    val palette by model.theme.collectAsStateWithLifecycle()
    val mode by model.mode.collectAsStateWithLifecycle()
    val dark = mode == "dark" || (mode == "system" && isSystemInDarkTheme())
    val activity = LocalContext.current as? Activity
    SideEffect {
        activity?.window?.let { window ->
            WindowCompat.getInsetsController(window, window.decorView).apply {
                isAppearanceLightStatusBars = !dark
                isAppearanceLightNavigationBars = !dark
            }
        }
    }
    val width = currentWindowAdaptiveInfo().windowSizeClass.windowWidthSizeClass
    val compact = width == WindowWidthSizeClass.COMPACT
    val expanded = width == WindowWidthSizeClass.EXPANDED
    val snackbar = remember { SnackbarHostState() }
    LaunchedEffect(model) { model.messages.collect { snackbar.showSnackbar(it) } }
    val paper by model.paper.collectAsStateWithLifecycle()
    val offline by model.offline.collectAsStateWithLifecycle()
    val immersive = offline || page == Destination.Workbench && paper != null
    val savedPages = androidx.compose.runtime.saveable.rememberSaveableStateHolder()
    BackHandler(page != Destination.Today && !immersive) { model.page.value = Destination.Today }
    val icons = listOf(Icons.Default.Home, Icons.AutoMirrored.Filled.List, Icons.Default.Edit, Icons.Default.Refresh, Icons.Default.Settings)
    val body: @Composable () -> Unit = {
        if (offline) OfflinePage(model) else savedPages.SaveableStateProvider(page.name) { when (page) {
            Destination.Today -> Dashboard(model, expanded)
            Destination.Workbench -> Workbench(model, expanded)
            Destination.Words -> WordsPage(model)
            Destination.Review -> ReviewPage(model)
            Destination.Settings -> SettingsPage(model)
        } }
    }
    FolioTheme(palette, dark) {
        Scaffold(containerColor = MaterialTheme.colorScheme.background, snackbarHost = { SnackbarHost(snackbar) },
            contentWindowInsets = WindowInsets.safeDrawing,
            bottomBar = {
                if (compact && !immersive) NavigationBar {
                    Destination.entries.forEachIndexed { index, item ->
                        NavigationBarItem(page == item, { model.page.value = item },
                            icon = { Icon(icons[index], null) }, label = { Text(item.label) })
                    }
                }
            }) { padding ->
            Row(Modifier.fillMaxSize().padding(padding)) {
                if (!compact && !immersive) NavigationRail(containerColor = MaterialTheme.colorScheme.surface) {
                    Spacer(Modifier.height(12.dp))
                    Destination.entries.forEachIndexed { index, item ->
                        NavigationRailItem(page == item, { model.page.value = item },
                            icon = { Icon(icons[index], null) }, label = { Text(item.label) })
                    }
                }
                Box(Modifier.weight(1f).fillMaxHeight().imePadding()) { body() }
            }
        }
    }
}

@Composable
internal fun Heading(title: String, detail: String = "") {
    Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
        Text(title, style = MaterialTheme.typography.headlineMedium)
        if (detail.isNotBlank()) Text(detail, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
internal fun StudyCard(modifier: Modifier = Modifier, content: @Composable ColumnScope.() -> Unit) {
    Card(modifier, colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)) {
        Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp), content = content)
    }
}

@Composable
internal fun ExamPicker(exam: String, select: (String) -> Unit) {
    Row(horizontalArrangement = Arrangement.spacedBy(7.dp)) {
        listOf("cet4" to "四级", "cet6" to "六级", "kaoyan" to "考研").forEach { (key, label) ->
            FilterChip(exam == key, { select(key) }, { Text(label) })
        }
    }
}

@Composable
private fun Dashboard(model: FolioModel, expanded: Boolean) {
    val state by model.archive.collectAsStateWithLifecycle()
    val exam by model.exam.collectAsStateWithLifecycle()
    val date by model.countdown.collectAsStateWithLifecycle()
    val goal by model.goal.collectAsStateWithLifecycle()
    val lastPaper by model.lastPaper.collectAsStateWithLifecycle()
    val context = LocalContext.current
    val today = LocalDate.now()
    val snapshot = state.obj("snapshot")
    val daily = snapshot.obj("vocab_study").obj("daily_stats")
    fun words(day: LocalDate) = daily.obj(day.toString()).values.filterIsInstance<JsonObject>()
        .sumOf { (it.num("words") + it.num("reviews")).toInt() }
    val learned = words(today)
    val streak = generateSequence(if (learned > 0) today else today.minusDays(1)) { it.minusDays(1) }
        .take(366).takeWhile { words(it) > 0 }.count()
    val countdown = runCatching { ChronoUnit.DAYS.between(today, LocalDate.parse(date)) }.getOrNull()
    val cards = snapshot.rows("vocabulary")
    val dailyCard: @Composable (Modifier) -> Unit = { modifier ->
        StudyCard(modifier) {
            Text("考试倒计时", style = MaterialTheme.typography.titleLarge)
            ExamPicker(exam, model::selectExam)
            Text(when {
                countdown == null -> "请选择考试日期"
                countdown == 0L -> "今天考试"
                countdown > 0 -> "距离考试还有 $countdown 天"
                else -> "考试日期已过 ${-countdown} 天"
            })
            OutlinedButton({
                val selected = runCatching { LocalDate.parse(date) }.getOrDefault(today)
                DatePickerDialog(context, { _, year, month, day -> model.date(LocalDate.of(year, month + 1, day).toString()) },
                    selected.year, selected.monthValue - 1, selected.dayOfMonth).show()
            }) { Text(date.ifBlank { "选择年 / 月 / 日" }) }
        }
    }
    val targetCard: @Composable (Modifier) -> Unit = { modifier ->
        StudyCard(modifier) {
            Text("今日目标", style = MaterialTheme.typography.titleLarge)
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(15.dp)) {
                CircularProgressIndicator(progress = { (learned.toFloat() / goal).coerceIn(0f, 1f) }, Modifier.size(54.dp))
                Column { Text("$learned / $goal 词"); Text("连续学习 $streak 天") }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(model::resumePaper) { Text(if (lastPaper.isEmpty()) "打开试卷" else "继续上次试卷") }
                OutlinedButton({ model.page.value = Destination.Words }) { Text("去背词") }
            }
        }
    }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(PageSpace),
        verticalArrangement = Arrangement.spacedBy(14.dp)) {
        Heading("今日日课", "素笺研习 · Verba Folio")
        if (expanded) Row(horizontalArrangement = Arrangement.spacedBy(14.dp)) {
            dailyCard(Modifier.weight(1f)); targetCard(Modifier.weight(1f))
        } else { dailyCard(Modifier); targetCard(Modifier) }
        StudyCard {
            Text("近 7 天复习负荷", style = MaterialTheme.typography.titleLarge)
            val loads = (0L..6L).map { day ->
                val start = today.plusDays(day).atStartOfDay(java.time.ZoneId.systemDefault()).toEpochSecond()
                val end = today.plusDays(day + 1).atStartOfDay(java.time.ZoneId.systemDefault()).toEpochSecond()
                cards.count { card -> card.num("due") < end && (day == 0L || card.num("due") >= start) }
            }
            loads.forEachIndexed { index, count ->
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text(if (index == 0) "今天" else today.plusDays(index.toLong()).toString().substring(5), Modifier.width(51.dp))
                    LinearProgressIndicator(progress = { count.toFloat() / (loads.maxOrNull() ?: 1).coerceAtLeast(1) }, Modifier.weight(1f))
                    Text(count.toString())
                }
            }
        }
    }
}

@Composable
private fun ReviewPage(model: FolioModel) {
    val archive by model.archive.collectAsStateWithLifecycle()
    val records = archive.obj("web_records")
    val chosen = records.rows("attempts").sortedBy { it.num("submitted_at") }.associateBy { it.str("uid") }
    val mastered = records.rows("mastery").filter { (it["resolved"] as? JsonPrimitive)?.booleanOrNull == true }.map { it.str("uid") }.toSet()
    val nativeWrong = archive.obj("snapshot").obj("study").rows("wrong_book").filter {
        (it["resolved"] as? JsonPrimitive)?.booleanOrNull != true && it.str("uid").isNotBlank()
    }
    val mistakes = (chosen.values.filter { row -> row.str("chosen").isNotBlank() && row.str("chosen") != row.str("answer") } +
        nativeWrong).distinctBy { it.str("uid") }.filter { it.str("uid") !in mastered }.reversed()
    androidx.compose.foundation.lazy.LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(PageSpace),
        verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item { Heading("复习", "整理错题与到期词卡") }
        item { Button({ model.reviewDue.value = true; model.page.value = Destination.Words }) { Text("开始间隔复习") } }
        if (mistakes.isEmpty()) item { StudyCard { Text("当前没有待复习的错题。") } }
        items(mistakes.size, key = { mistakes[it].str("uid") }) { index ->
            val row = mistakes[index]
            StudyCard {
                Text("${row.str("paper_key").ifBlank { row.str("uid").substringBefore(':') }} · 第 ${row.str("q_no").ifBlank {
                    row.str("uid").substringAfterLast(':')
                }} 题")
                if (row.str("chosen").isNotBlank()) Text("作答 ${row.str("chosen")} · 答案 ${row.str("answer")}")
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    TextButton({ model.openWrong(row) }) { Text("打开原题") }
                    TextButton({ model.resolveWrong(row.str("uid")) }) { Text("标记已掌握") }
                }
            }
        }
    }
}
