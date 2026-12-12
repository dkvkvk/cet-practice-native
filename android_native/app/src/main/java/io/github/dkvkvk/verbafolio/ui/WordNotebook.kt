package io.github.dkvkvk.verbafolio.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.dkvkvk.verbafolio.domain.*
import kotlinx.serialization.json.*

@Composable
internal fun WordNotebook(model: FolioModel, entries: List<JsonObject>, close: () -> Unit) {
    val pronounce = rememberPronounce(model)
    var query by rememberSaveable { mutableStateOf("") }
    var edit by rememberSaveable { mutableStateOf("") }
    fun tags(row: JsonObject) = row.items("tags").filterIsInstance<JsonPrimitive>().joinToString("，") { it.content }
    val filtered = remember(entries, query) {
        entries.filter { row ->
            query.isBlank() || listOf(row.str("term"), row.str("meaning"), tags(row)).any { it.contains(query.trim(), true) }
        }.sortedByDescending { it.num("updated_at") }
    }
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
        Text("个人词本 · ${entries.size}", style = MaterialTheme.typography.titleLarge)
        TextButton({ close(); model.startWords(DUE) }) { Text("到期复习") }
    }
    OutlinedTextField(query, { query = it }, singleLine = true, modifier = Modifier.fillMaxWidth(),
        label = { Text("搜索单词、释义或标签") })
    if (filtered.isEmpty()) Text(if (entries.isEmpty()) "在真题中长按选词，或在背词时点「收入词本」。" else "没有匹配的词。")
    LazyColumn {
        items(filtered, key = { it.str("term") }) { row ->
            val term = row.str("term")
            ListItem(headlineContent = { Text(term) },
                supportingContent = { Text(listOf(row.str("meaning"), tags(row)).filter(String::isNotBlank)
                    .joinToString(" · ").ifBlank { "点此补充释义" }, maxLines = 2, overflow = TextOverflow.Ellipsis) },
                trailingContent = { TextButton({ pronounce(term) }) { Text("发音") } },
                modifier = Modifier.clickable { edit = term })
        }
    }
    entries.find { it.str("term") == edit }?.let { row ->
        var meaning by rememberSaveable(edit) { mutableStateOf(row.str("meaning")) }
        var labels by rememberSaveable(edit) { mutableStateOf(tags(row)) }
        AlertDialog(onDismissRequest = { edit = "" }, title = { Text(edit) }, text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(meaning, { meaning = it.take(3000) }, label = { Text("释义") }, maxLines = 5)
                OutlinedTextField(labels, { labels = it.take(320) }, label = { Text("标签，用逗号分隔") }, maxLines = 2)
                row.rows("contexts").forEach { source ->
                    Text(source.str("sentence"))
                    TextButton({ edit = ""; close(); model.openWrong(source) }) {
                        Text(source.str("title").ifBlank { "回到真题" })
                    }
                }
            }
        }, confirmButton = { TextButton({
            model.editWord(edit, meaning, labels.split(',', '，', '、'))
            edit = ""
        }) { Text("保存") } }, dismissButton = { TextButton({ edit = "" }) { Text("取消") } })
    }
}
