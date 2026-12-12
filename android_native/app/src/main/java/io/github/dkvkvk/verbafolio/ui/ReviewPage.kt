package io.github.dkvkvk.verbafolio.ui

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import io.github.dkvkvk.verbafolio.domain.*
import kotlinx.coroutines.delay

@Composable
internal fun ReviewPage(model: FolioModel) {
    val archive by model.archive.collectAsStateWithLifecycle()
    val snapshot = archive.obj("snapshot")
    val now by produceState(System.currentTimeMillis() / 1000) {
        while (true) { delay(60000); value = System.currentTimeMillis() / 1000 }
    }
    val due = remember(snapshot, now) { Vocabulary.queue(snapshot, now).size }
    val words = remember(snapshot) { Vocabulary.mistakes(snapshot).size }
    val mistakes = remember(archive) { Review.mistakes(archive) }
    val favorites = remember(archive) { Review.favorites(archive) }
    val highlights = remember(archive) { Review.highlights(archive) }
    var type by rememberSaveable { mutableStateOf("错题") }
    var exam by rememberSaveable { mutableStateOf("") }
    var section by rememberSaveable(type, exam) { mutableStateOf("") }
    var showMastered by rememberSaveable { mutableStateOf(false) }
    val selected = when (type) {
        "收藏" -> favorites
        "摘抄" -> highlights
        else -> mistakes.filter { it.mastered == showMastered }
    }
    val filtered = selected.filter { entry -> exam.isBlank() || model.repository.header(entry.key)?.exam == exam }
    val labels = filtered.map { it.label }.distinct()
    val visible = filtered.filter { section !in labels || it.label == section }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(horizontal = 16.dp, vertical = 14.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            Text(Writing.stats(archive.obj("web_records")))
            Heading("温故复习", "待重做 ${mistakes.count { !it.mastered }} 题 · 到期 $due 词")
            Spacer(Modifier.height(12.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button({ model.startWords(DUE) }, Modifier.weight(1f), contentPadding = PaddingValues(horizontal = 6.dp)) {
                    Text("到期复习 · $due")
                }
                OutlinedButton({ model.startWords(WRONG) }, Modifier.weight(1f), contentPadding = PaddingValues(horizontal = 6.dp)) {
                    Text("错词重练 · $words")
                }
            }
        }
        item {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf("错题", "收藏", "摘抄").forEach { name ->
                    FilterChip(type == name, { type = name }, { Text(name) })
                }
            }
            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                listOf("" to "全部", "cet4" to "四级", "cet6" to "六级", "kaoyan" to "考研").forEach { (key, name) ->
                    FilterChip(key == exam, { exam = key }, { Text(name) })
                }
            }
            if (labels.size > 1) Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                (listOf("") + labels).forEach { name ->
                    FilterChip(name == section || name.isEmpty() && section !in labels, { section = name },
                        { Text(name.ifEmpty { "全部题型" }) })
                }
            }
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Text((if (type == "错题" && showMastered) "已掌握" else type) + " · " + visible.size,
                    style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
                if (type == "错题") TextButton({ showMastered = !showMastered; section = "" }) {
                    Text(if (showMastered) "查看待重做" else "查看已掌握")
                }
            }
        }
        if (visible.isEmpty()) item {
            StudyCard {
                Text(when (type) {
                    "收藏" -> "在题号旁点爱心，稍后可以从这里回到那一题。"
                    "摘抄" -> "长按选取真题原文或听力原文，标注后会显示在这里。"
                    else -> if (showMastered) "暂无已掌握的题目。" else "这里没有待重做的错题。"
                })
                TextButton({ model.page.value = Destination.Workbench }) { Text("去练真题") }
            }
        }
        items(visible, key = { type + it.key + it.uid + it.record.str("id") + it.number }) { item ->
            val row = item.record
            val paper = model.repository.header(item.key)
            StudyCard {
                Text(paper?.title ?: row.str("title").ifEmpty { "历史试卷" }, style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                if (type == "摘抄") {
                    Text(row.str("text"), maxLines = 4, overflow = TextOverflow.Ellipsis)
                    if (row.str("note").isNotBlank()) Text(row.str("note"), color = MaterialTheme.colorScheme.primary)
                    TextButton({ model.openWrong(row, highlight = true) }) { Text("回到原文") }
                } else {
                    Text(item.label + (if (item.number.isEmpty()) "" else " · 第 ${item.number} 题") +
                        if (item.errors > 0) " · 错 ${item.errors} 次" else "", style = MaterialTheme.typography.titleMedium)
                    if (row.str("stem").isNotBlank()) Text(row.str("stem"), maxLines = 2, overflow = TextOverflow.Ellipsis)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        if (type == "错题") {
                            Button({ model.openWrong(row, redo = true) }) { Text("重做") }
                            TextButton({ model.resolveWrong(item.uid, !item.mastered) }) {
                                Text(if (item.mastered) "移回错题" else "已掌握")
                            }
                        }
                        TextButton({ model.openWrong(row) }) { Text("打开原题") }
                    }
                }
            }
        }
    }
}
