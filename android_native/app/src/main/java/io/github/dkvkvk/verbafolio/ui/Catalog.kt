package io.github.dkvkvk.verbafolio.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import io.github.dkvkvk.verbafolio.data.BANK
import io.github.dkvkvk.verbafolio.domain.*
import kotlinx.serialization.json.JsonObject

@Composable
internal fun Catalog(model: FolioModel) {
    var studio by rememberSaveable { mutableStateOf(false) }
    if (studio) { WritingStudio(model) { studio = false }; return }
    val papers by model.papers.collectAsStateWithLifecycle()
    val exam by model.exam.collectAsStateWithLifecycle()
    val library = model.library
    val jobs by library.transfers.collectAsStateWithLifecycle()
    val available by library.available.collectAsStateWithLifecycle()
    val archive by model.archive.collectAsStateWithLifecycle()
    val progress by model.paperProgress.collectAsStateWithLifecycle()
    val opening by model.opening.collectAsStateWithLifecycle()
    val failed by model.failedPaper.collectAsStateWithLifecycle()
    val previous by model.lastPaper.collectAsStateWithLifecycle()
    var filter by rememberSaveable(exam) { mutableStateOf("全部") }
    val attempted = remember(archive) {
        val records = archive.obj("web_records")
        (records.rows("attempts") + records.rows("compositions")).mapTo(mutableSetOf()) { it.str("paper_key") }
    }
    val groups = papers.filter { row ->
        val state = progress[row.key]
        when (filter) {
            "已离线" -> row.key in available
            "已完成" -> state?.complete == true
            "进行中" -> state?.complete != true && (state != null || row.key in attempted)
            "未开始" -> state == null && row.key !in attempted
            else -> true
        }
    }.groupBy { it.title.take(4) }
    var year by rememberSaveable(exam, filter) { mutableStateOf("") }
    val job = jobs[BANK]
    val latest = papers.find { it.key == previous }
    BackHandler(opening != null || failed != null) { model.closePaper() }
    Column(Modifier.fillMaxSize().padding(horizontal = 16.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(top = 12.dp)) {
            Text("真题文库", style = MaterialTheme.typography.headlineMedium, modifier = Modifier.weight(1f))
            TextButton({ studio = true }) { Text("写译专项") }
            TextButton({ model.offline.value = true }) {
                Text(if (job?.active == true) job.message else "离线管理")
            }
        }
        ExamPicker(exam, model::selectExam)
        LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            items(listOf("全部", "进行中", "未开始", "已完成", "已离线")) { value ->
                FilterChip(filter == value, { filter = value }, { Text(value) })
            }
        }
        if (groups.size > 1) LazyRow(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            items(listOf("") + groups.keys) { value ->
                TextButton({ year = value }, contentPadding = PaddingValues(horizontal = 4.dp)) {
                    Text(value.ifEmpty { "各年份" }, color = if (value == year) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.outline,
                        style = if (value == year) MaterialTheme.typography.titleMedium else MaterialTheme.typography.bodyMedium)
                }
            }
        }
        if (opening != null) LinearProgressIndicator(Modifier.fillMaxWidth())
        failed?.let { header ->
            StudyCard {
                Text("暂时无法打开这套卷，请检查网络或下载离线题库。")
                Row {
                    TextButton({ model.open(header) }) { Text("重新加载") }
                    TextButton({ model.offline.value = true }) { Text("离线管理") }
                }
            }
        }
        key(exam, filter, year) {
            LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 16.dp),
                verticalArrangement = Arrangement.spacedBy(9.dp)) {
                if (latest != null && filter == "全部" && year.isEmpty()) item {
                    FilledTonalButton(model::resumePaper, Modifier.fillMaxWidth()) { Text("继续 · " + latest.title) }
                }
                if (groups.isEmpty()) item {
                    Text(if (papers.isEmpty()) "正在整理目录…" else "当前筛选下暂无试卷。")
                }
                groups.filterKeys { year == it || year !in groups }.forEach { (label, rows) ->
                    item { Text(label + " 年", style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(top = 6.dp)) }
                    items(rows, key = PaperHeader::key) { header ->
                        val state = progress[header.key]
                        OutlinedCard(onClick = { model.open(header) }, modifier = Modifier.fillMaxWidth()) {
                            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                Text(header.title, style = MaterialTheme.typography.titleMedium)
                                val info = listOfNotNull(
                                    when {
                                        state?.complete == true -> "已完成"
                                        state != null -> "已答 ${state.count} 题"
                                        header.key in attempted -> "有练习记录"
                                        else -> "未开始"
                                    },
                                    if (header.audio != null) "含听力" else null,
                                    if (header.key in available) "已离线" else null
                                )
                                Text(info.joinToString("  ·  "), style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                        }
                    }
                }
            }
        }
    }
}
