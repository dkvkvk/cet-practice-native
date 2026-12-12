package io.github.dkvkvk.verbafolio.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import io.github.dkvkvk.verbafolio.domain.*
import kotlinx.coroutines.*
import kotlinx.serialization.json.*

private val exams = mapOf("cet4" to "四级", "cet6" to "六级", "kaoyan" to "考研")
private val types = mapOf("writing" to "写作", "translation" to "翻译")
private fun JsonObject.id() = str("paper_key") to str("uid")

@Composable
private fun Pick(label: String, values: List<String>, select: (String) -> Unit) {
    var open by remember { mutableStateOf(false) }
    Box {
        OutlinedButton({ open = true }) { Text("$label ▾") }
        DropdownMenu(open, { open = false }) {
            values.forEach { v -> DropdownMenuItem({ Text(v) }, { select(v); open = false }) }
        }
    }
}

@Composable
private fun Tools(content: @Composable RowScope.() -> Unit) {
    Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp), content = content)
}

@Composable
internal fun WritingStudio(model: FolioModel, exit: () -> Unit) {
    val state by model.archive.collectAsStateWithLifecycle()
    val records = state.obj("web_records")
    val rows = remember(records) { records.rows("compositions").associateBy { it.id() } }
    val guide = remember { Json.parseToJsonElement(model.assets.asset("writing-guide.json")).jsonObject }
    val tasks by produceState<List<JsonObject>>(emptyList()) {
        value = withContext(Dispatchers.Default) { Json.parseToJsonElement(model.assets.asset("writing-tasks.json")).jsonArray.map { it.jsonObject } }
    }
    var active by rememberSaveable { mutableStateOf("") }
    var custom by rememberSaveable { mutableStateOf("") }
    var creating by rememberSaveable { mutableStateOf(false) }
    var exam by rememberSaveable { mutableStateOf("全部考试") }
    var type by rememberSaveable { mutableStateOf("全部题型") }
    var year by rememberSaveable { mutableStateOf("年份") }
    var status by rememberSaveable { mutableStateOf("状态") }
    fun back() { if (active.isEmpty()) exit() else active = "" }
    BackHandler { back() }
    if (active.isNotEmpty()) {
        val task = remember(active) { Json.parseToJsonElement(active).jsonObject }
        key(task.id()) { StudioEditor(task, rows[task.id()], guide, model, ::back) }
        return
    }
    fun stage(t: JsonObject): String {
        val row = rows[t.id()]
        return when {
            row?.containsKey("selfScore") == true -> "已自评"
            row?.str("draft").isNullOrEmpty() -> "未写"
            else -> "草稿"
        }
    }
    val all = rows.values.filter { it.str("customPrompt").isNotEmpty() } + tasks
    val filtered = all.filter { t ->
        (exam == "全部考试" || exams[t.str("exam")] == exam) && (type == "全部题型" || types[t.str("type")] == type) &&
            (year == "年份" || t.str("year") == year) && (status == "状态" || stage(t) == status)
    }
    Column(Modifier.fillMaxSize().imePadding().padding(horizontal = 14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Tools { TextButton(::back) { Text("← 真题") }; Text("写译工坊", style = MaterialTheme.typography.headlineMedium) }
        Text(Writing.stats(records))
        Tools {
            Pick(exam, listOf("全部考试") + exams.values) { exam = it }
            Pick(type, listOf("全部题型") + types.values) { type = it }
            Pick(year, listOf("年份") + tasks.map { it.str("year") }.distinct().sortedDescending()) { year = it }
            Pick(status, listOf("状态","未写","草稿","已自评")) { status = it }
        }
        Tools {
            Button({ active = filtered.random().toString() }, enabled = filtered.isNotEmpty()) { Text("随机抽一题") }
            TextButton({ creating = true }) { Text("自定义题目") }
            Text("共 " + filtered.size + " 题")
        }
        if (creating) AlertDialog(onDismissRequest = { creating = false }, title = { Text("自拟题目") }, text = {
            Column {
                Text((exams.values.find { it == exam } ?: "四级") + (types.values.find { it == type } ?: "写作") + " · 可在列表筛选中更改")
                OutlinedTextField(custom, { custom = it }, label = { Text("题目或原文") })
            }
        }, confirmButton = {
            TextButton({
                val kind = types.entries.find { it.value == type }?.key ?: "writing"
                active = buildJsonObject {
                    put("paper_key","custom"); put("uid","custom-" + java.util.UUID.randomUUID())
                    put("exam",exams.entries.find { it.value == exam }?.key ?: "cet4")
                    put("type",kind); put("taskType",kind); put("customPrompt",custom)
                }.toString()
                creating = false; custom = ""
            }, enabled = custom.isNotBlank()) { Text("开始练习") }
        })
        LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            itemsIndexed(filtered) { i, task ->
                OutlinedCard({ active = task.toString() }, Modifier.fillMaxWidth().testTag("studio-task-$i")) {
                    Column(Modifier.padding(14.dp)) {
                        Text(task.str("title").ifBlank { "自拟题目" } + " · " + types[task.str("type")] + " · " + stage(task),
                            color = MaterialTheme.colorScheme.primary)
                        Text(task.str("prompt").ifBlank { task.str("customPrompt") }, maxLines = 2)
                    }
                }
            }
        }
    }
}

@Composable
private fun StudioEditor(task: JsonObject, previous: JsonObject?, guide: JsonObject, model: FolioModel, back: () -> Unit) {
    val prompt = task.str("prompt").ifBlank { task.str("customPrompt") }
    val reference = task.str("reference")
    var record by remember { mutableStateOf(previous ?: buildJsonObject {
        listOf("uid","paper_key","exam","type","taskType","customPrompt").forEach { k -> task[k]?.let { put(k,it) } }
        put("draft",""); put("ai_feedback",""); put("rubric_checks", JsonArray(emptyList()))
    }) }
    fun save(change: JsonObjectBuilder.() -> Unit) {
        record = buildJsonObject {
            record.forEach { (k,v) -> put(k,v) }
            change()
            put("updated_at", maxOf(record.num("updated_at") + .001, System.currentTimeMillis()/1000.0))
        }
        model.saveStudio(record)
    }
    LaunchedEffect(Unit) { if (previous == null && task.containsKey("customPrompt")) save {} }
    var draft by rememberSaveable(stateSaver = TextFieldValue.Saver) { mutableStateOf(TextFieldValue(record.str("draft"))) }
    var running by remember { mutableStateOf(false) }
    var review by rememberSaveable { mutableStateOf(false) }
    var bank by rememberSaveable { mutableStateOf(false) }
    var message by remember { mutableStateOf("") }
    val clipboard = LocalClipboardManager.current
    val report = remember(draft.text) { Writing.check(draft.text, task, guide) }
    val duration = record.num("durationSec").toInt()
    val left = (1800-duration).coerceAtLeast(0)
    LaunchedEffect(running) {
        while (running) {
            delay(1000)
            val elapsed = record.num("durationSec").toInt()+1
            save { put("durationSec",elapsed) }
            if (elapsed>=1800) running = false
        }
    }
    fun update(v: TextFieldValue) {
        if (draft.text != v.text) save { put("draft",v.text); put("ai_feedback","") }
        draft = v
    }
    val scroll = rememberScrollState()
    val scope = rememberCoroutineScope()
    BoxWithConstraints(Modifier.fillMaxSize().imePadding().padding(horizontal = 16.dp)) {
        val wide = maxWidth >= 800.dp
        val source: @Composable () -> Unit = {
            Text(task.str("title").ifBlank { "自拟题目" } + " · " + types[task.str("type")], color = MaterialTheme.colorScheme.primary)
            Text(prompt, style = MaterialTheme.typography.bodyLarge)
            val images = task.items("images")
            if (images.isNotEmpty()) {
                LaunchedEffect(Unit) { model.loadStudioImages(task.str("paper_key")) }
                images.forEach { image -> PaperImage(model,image.jsonPrimitive.content.substringAfterLast('/')) {
                    model.loadStudioImages(task.str("paper_key"))
                } }
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(18.dp)) {
            if (wide) Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(12.dp)) {
                if (review) Reference(reference, model) else source()
            }
            Column(Modifier.weight(1f).verticalScroll(scroll), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Tools {
                    TextButton(back) { Text("← 写译专项") }
                    TextButton({ running = !running }, enabled = left > 0) { Text("%02d:%02d".format(left/60,left%60) + if(running)" 暂停" else " 开始") }
                    TextButton({ running=false;save { put("durationSec",0) } }) { Text("重置") }
                }
                if (!wide && !review) source()
                val target = report.target
                Text("" + report.count + " 词　" + if(target==null)"按原文完整表达" else "目标 " + target.first + "–" + target.last + " 词",
                    style = MaterialTheme.typography.titleMedium)
                if(target!=null) LinearProgressIndicator({ (report.count.toFloat()/target.last).coerceAtMost(1f) }, Modifier.fillMaxWidth())
                if (!review) {
                    OutlinedTextField(draft, ::update, Modifier.fillMaxWidth().testTag("studio-draft"), minLines=7,maxLines=14,
                        label = { Text("我的习作") }, placeholder = { Text("从第一句开始…") })
                    Tools {
                        OutlinedButton({ bank = true }) { Text("高分表达") }
                        Button({
                            running=false;review=true;save { put("completed_at",System.currentTimeMillis()/1000.0) }
                            scope.launch { scroll.scrollTo(0) }
                        }, enabled=draft.text.isNotBlank()) { Text("完成与复盘") }
                    }
                } else {
                    TextButton({ review=false }) { Text("继续修订") }
                    Text(report.summary)
                    report.notes.forEach { Text(it,color=MaterialTheme.colorScheme.primary) }
                    Text("我的习作", style=MaterialTheme.typography.titleLarge)
                    Text(draft.text)
                    if (!wide) Reference(reference,model)
                    Evaluation(record,guide) { patch -> save { patch.forEach { (k,v)->put(k,v) } } }
                }
                Tools {
                    TextButton({
                        val revision=buildJsonObject { put("text", draft.text); put("at",System.currentTimeMillis()/1000.0) }
                        save { put("revisions",JsonArray(record.items("revisions")+revision)) }
                        message="已保存 v"+record.items("revisions").size
                    },enabled=draft.text.isNotBlank()) { Text("保存稿件") }
                    TextButton({
                        clipboard.setText(AnnotatedString("请按审题、结构、词汇、句式、语法五维各 0–3 分批改，给出逐句纠错、理由和润色全文。\n题目\n$prompt\n习作\n"+draft.text))
                        message="已复制题目和习作"
                    }) { Text("复制 AI 批改提示词") }
                }
                if(message.isNotEmpty()) Text(message)
                Spacer(Modifier.height(28.dp))
            }
        }
    }
    if(bank) PhraseSheet(guide,task.str("exam"),{bank=false}) { phrase ->
        val pos = draft.selection.min
        update(TextFieldValue(draft.text.replaceRange(pos,draft.selection.max,phrase),TextRange(pos+phrase.length)))
        bank=false
    }
}

@Composable
private fun Reference(text: String, model: FolioModel) {
    Text("参考作答 · 选词查义",style=MaterialTheme.typography.titleLarge)
    if(text.isEmpty()){Text("暂无参考作答");return}
    var value by remember { mutableStateOf(TextFieldValue(text)) }
    OutlinedTextField(value,{value=it},Modifier.fillMaxWidth(),readOnly=true)
    if(!value.selection.collapsed) {
        val term=text.substring(value.selection.min,value.selection.max).trim().take(160)
        val meaning by produceState("",term){ this.value=model.lookup(term).meaning }
        Text(meaning.ifBlank { "暂无本地释义" })
        TextButton({model.collect(term,text)}) { Text("收入生词本") }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun PhraseSheet(guide: JsonObject, exam: String, close: ()->Unit, insert: (String)->Unit) {
    var search by remember { mutableStateOf("") }
    var group by remember { mutableStateOf("全部分类") }
    val phrases=guide.rows("phrases")
    ModalBottomSheet(onDismissRequest=close) {
        LazyColumn(Modifier.fillMaxWidth().imePadding().padding(16.dp)) {
            item {
                OutlinedTextField(search,{search=it},label={Text("搜索表达")})
                Pick(group,listOf("全部分类")+phrases.map{it.str("group")}.distinct()){group=it}
            }
            items(phrases.filter { JsonPrimitive(exam) in it.items("exams") && (group=="全部分类"||it.str("group")==group) &&
                (it.str("en")+it.str("zh")).contains(search,true) }) { p ->
                ListItem(headlineContent={Text(p.str("en")+" · "+p.str("zh"))},supportingContent={Text(p.str("example"))},
                    modifier=Modifier.clickable { insert(p.str("en")+" ") })
            }
        }
    }
}

@Composable
private fun Evaluation(record: JsonObject, guide: JsonObject, save: (JsonObject)->Unit) {
    var scores by remember { mutableStateOf(List(5) { (record.items("rubric").getOrNull(it) as? JsonPrimitive)?.intOrNull ?: 0 }) }
    Text("五维自评　"+scores.sum()+" / 15",style=MaterialTheme.typography.titleLarge)
    guide.items("dimensions").forEachIndexed { i, dim ->
        Tools {
            Text(dim.jsonPrimitive.content, Modifier.padding(top=12.dp))
            (0..3).forEach { n -> FilterChip(scores[i]==n,{scores=scores.toMutableList().apply { set(i,n) }},{Text("$n")}) }
        }
    }
    Button({save(buildJsonObject {
        put("selfScore",scores.sum()); put("rubric",JsonArray(scores.map(::JsonPrimitive)))
        put("scoreHistory",JsonArray(record.items("scoreHistory")+JsonPrimitive(scores.sum())))
    })}) { Text("记录自评") }
    Text("历史趋势　"+record.items("scoreHistory").joinToString(" ") { "▁▂▃▄▅▆▇█"[(it.jsonPrimitive.int/2).coerceIn(0,7)].toString()+it })
    OutlinedTextField(record.str("reflection"),{save(buildJsonObject{put("reflection",it)})},label={Text("复盘笔记")})
    val rev=record.rows("revisions")
    if (rev.size>=2) {
        var first by remember { mutableIntStateOf(0) }
        var last by remember(rev.size) { mutableIntStateOf(rev.lastIndex) }
        val names=rev.indices.map { if(it==0)"初稿 v1" else "润色稿 v"+(it+1) }
        Tools {
            Pick(names[first],names){first=names.indexOf(it)}
            Pick(names[last],names){last=names.indexOf(it)}
        }
        val changes by produceState("",first,last) {
            value=withContext(Dispatchers.Default){Writing.diff(rev[first].str("text"),rev[last].str("text"))}
        }
        Text(changes)
    }
}
