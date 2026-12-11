package io.github.dkvkvk.verbafolio.ui

import android.app.Application
import android.net.Uri
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import io.github.dkvkvk.verbafolio.data.*
import io.github.dkvkvk.verbafolio.data.Assets.Companion.copyBounded
import io.github.dkvkvk.verbafolio.domain.*
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.*
import kotlinx.serialization.json.*
import java.io.ByteArrayOutputStream

enum class Destination(val label: String) { Today("今日"), Workbench("研习"), Words("拾词"), Review("复习"), Settings("设置") }

class FolioModel(app: Application) : AndroidViewModel(app) {
    private val resolver = app.contentResolver
    private val store = LearningStore(app)
    private val prefs = store.prefs
    val bank = PaperBank(app)
    val assets = Assets(app)
    val archive = store.data.stateIn(viewModelScope, SharingStarted.Eagerly, SyncMerge.empty)
    val page = MutableStateFlow(Destination.Today)
    val exam = MutableStateFlow(prefs.getString("exam", "cet6") ?: "cet6")
    val papers = MutableStateFlow(emptyList<PaperHeader>())
    val paper = MutableStateFlow<Paper?>(null)
    val part = MutableStateFlow("")
    val targetQuestion = MutableStateFlow("")
    val loading = MutableStateFlow(false)
    val transfer = MutableStateFlow<Float?>(null)
    val messages = MutableSharedFlow<String>(extraBufferCapacity = 8)
    val theme = MutableStateFlow(prefs.getString("palette", "paper") ?: "paper")
    val mode = MutableStateFlow(prefs.getString("appearance", "system") ?: "system")
    val scale = MutableStateFlow(prefs.getFloat("reading-scale", 1f))
    val book = MutableStateFlow("wordbook")
    val bookWords = MutableStateFlow(emptyList<Word>())
    val bookTitle = MutableStateFlow("核心词表")
    val countdown = MutableStateFlow(prefs.getString("exam-date-${exam.value}", "") ?: "")
    val goal = MutableStateFlow(prefs.getInt("daily-goal", 20))
    val gist = MutableStateFlow(prefs.getString("gist", "") ?: "")
    val audioBase = MutableStateFlow(prefs.getString("audio-base", "") ?: "")
    val lastPaper = MutableStateFlow(prefs.getString("paper", "") ?: "")
    val track = MutableStateFlow<Track?>(null)
    val nodes = MutableStateFlow(emptyList<String>())
    val cached = MutableStateFlow<String?>(null)
    val draftChoices = MutableStateFlow(emptyMap<String, String>())
    private var currentLoad: Job? = null
    private var trackLoad: Job? = null
    private var libraryLoad: Job? = null
    private val pendingDrafts = mutableMapOf<String, Job>()

    init {
        refreshList()
        loadBook(null)
        viewModelScope.launch {
            archive.collect { payload ->
                val settings = payload.obj("snapshot").obj("vocab_study").obj("settings")
                val syncedMode = settings.obj("theme_mode").str("value")
                if (syncedMode in setOf("system", "light", "dark")) mode.value = syncedMode
                when (settings.obj("reading_scale").str("value")) {
                    "compact" -> scale.value = .9f
                    "normal" -> scale.value = 1f
                    "large" -> scale.value = 1.2f
                }
                val syncedGoal = settings.obj("daily_goal").num("value").toInt()
                if (syncedGoal in 5..200) goal.value = syncedGoal
                val target = settings.obj("exam_target").str("value")
                if (target == exam.value || target.startsWith("kaoyan") && exam.value == "kaoyan") {
                    countdown.value = settings.obj("exam_date").str("value")
                }
            }
        }
    }
    private fun report(failure: Throwable) { messages.tryEmit(failure.message?.take(130) ?: "操作未完成，请重试。") }
    private fun run(block: suspend CoroutineScope.() -> Unit) = viewModelScope.launch {
        try { block() } catch (error: CancellationException) { throw error } catch (error: Exception) { report(error) }
    }
    fun selectExam(value: String) {
        if (value == exam.value) return
        currentLoad?.cancel()
        trackLoad?.cancel()
        paper.value = null; track.value = null; nodes.value = emptyList(); cached.value = null
        exam.value = value
        countdown.value = prefs.getString("exam-date-$value", "") ?: ""
        prefs.edit().putString("exam", value).apply()
        refreshList()
    }
    private fun refreshList() {
        val selected = exam.value
        run {
            val list = withContext(Dispatchers.IO) { bank.list(selected) }
            if (selected == exam.value) papers.value = list
        }
    }
    fun install(uri: Uri? = null) {
        if (loading.value) return
        loading.value = true
        run {
            try {
                withContext(Dispatchers.IO) {
                    val input = if (uri == null) assets.bankArchive { transfer.value = it }.inputStream()
                        else resolver.openInputStream(uri) ?: error("无法打开题库文件。")
                    bank.install(input)
                }
                refreshList()
                messages.tryEmit("题库已安装，可断网使用。")
            } finally { transfer.value = null; loading.value = false }
        }
    }
    fun open(header: PaperHeader, uid: String = "") {
        currentLoad?.cancel()
        page.value = Destination.Workbench
        currentLoad = run {
            val loaded = withContext(Dispatchers.IO) { bank.paper(header) }
            paper.value = loaded
            lastPaper.value = header.key
            prefs.edit().putString("paper", header.key).putString("paper-exam", header.exam).apply()
            val requested = loaded.parts.find { section -> section.items.any { it.uid == uid } }?.id
            val saved = prefs.getString("part-" + header.key, "")
            choosePart(requested ?: loaded.parts.find { it.id == saved }?.id.orEmpty().ifBlank { loaded.parts.first().id })
            targetQuestion.value = uid
            resolveAudio()
        }
    }
    fun resumePaper() {
        val previousExam = prefs.getString("paper-exam", exam.value) ?: exam.value
        if (previousExam != exam.value) selectExam(previousExam)
        page.value = Destination.Workbench
        val key = lastPaper.value
        if (key.isNotBlank()) run {
            withContext(Dispatchers.IO) { bank.list(previousExam).find { it.key == key } }?.let { open(it) }
        }
    }
    fun openWrong(row: JsonObject) = run {
        val key = row.str("paper_key").ifBlank { row.str("uid").substringBefore(':') }
        val type = when { key.startsWith("cet4-") -> "cet4"; key.contains("-kaoyan-") -> "kaoyan"; else -> "cet6" }
        val found = withContext(Dispatchers.IO) { bank.list(type).find { it.key == key } }
        if (found == null) messages.tryEmit("请先安装对应试卷。")
        else { selectExam(type); open(found, row.str("uid")) }
    }
    fun choosePart(id: String) {
        part.value = id
        paper.value?.let { prefs.edit().putString("part-" + it.header.key, id).apply() }
    }
    private fun resolveAudio() {
        trackLoad?.cancel()
        track.value = null; nodes.value = emptyList(); cached.value = null
        val path = paper.value?.header?.audio ?: return
        trackLoad = run {
            val result = withContext(Dispatchers.IO) {
                val manifest = assets.manifest
                manifest.find(path)?.let { Triple(it, Sources.audio(it, manifest.defaultBase, audioBase.value), assets.cachedAudio(it)?.path) }
            }
            if (result != null && paper.value?.header?.audio == path) {
                track.value = result.first; nodes.value = result.second; cached.value = result.third
            }
        }
    }
    fun cacheAudio(source: String) {
        val selected = track.value ?: return
        if (transfer.value != null) return
        transfer.value = 0f
        run {
            try {
                val file = withContext(Dispatchers.IO) { assets.saveAudio(selected, source) { transfer.value = it } }
                if (track.value == selected) cached.value = file.path
                messages.tryEmit("本套听力已离线缓存。")
            } finally { transfer.value = null }
        }
    }
    fun answer(question: Question, choice: String) {
        val current = paper.value ?: return
        val saved = archive.value.obj("web_records").rows("attempts").associate { it.str("uid") to it.str("chosen") }
        val selected = saved + draftChoices.value
        if (question.type == "blank" && current.parts.find { question in it.items }?.items.orEmpty()
            .any { it.uid != question.uid && selected[it.uid] == choice }) return
        draftChoices.value = draftChoices.value + (question.uid to choice)
        run { store.answer(current.header.key, question, choice) }
    }
    fun resolveWrong(uid: String) { run { store.mastery(uid, true) } }
    fun saveDraft(question: Question, text: String, checks: Set<Int>, done: Boolean = false) {
        val header = paper.value?.header ?: return
        pendingDrafts.remove(question.uid)?.cancel()
        pendingDrafts[question.uid] = run { store.draft(header.key, question, text, checks, done) }
    }
    fun annotate(passage: Passage, from: Int, to: Int, color: String, note: String, target: String = "passage") {
        val key = paper.value?.header?.key ?: return
        if (from >= to || to > passage.text.length || to - from > 8000) return
        run { store.highlight(key, passage.offset + from, passage.offset + to, passage.text.substring(from, to), color, note, target) }
    }
    fun lookup(term: String): String {
        val key = Practice.wordKey(term)
        val personal = archive.value.obj("snapshot").rows("vocabulary").find { Practice.wordKey(it.str("term")) == key }
        return personal?.str("meaning")?.ifBlank { null }
            ?: bookWords.value.find { Practice.wordKey(it.term) == key }?.meaning.orEmpty()
    }
    fun collect(term: String, sentence: String = "") {
        if (term.isBlank()) return
        val header = paper.value?.header
        val section = paper.value?.parts?.find { it.id == part.value }
        val source = if (header != null && sentence.isNotBlank()) buildJsonObject {
            put("paper_key", header.key); put("uid", section?.items?.firstOrNull()?.uid ?: header.key)
            put("title", header.title); put("sentence", sentence.take(800)); put("section", section?.type ?: "reading")
        } else null
        run { store.collect(Word(term.trim().take(160), lookup(term)), source); messages.tryEmit("已收入个人词本。") }
    }
    fun loadBook(selection: Book?, personal: Boolean = false) {
        libraryLoad?.cancel()
        libraryLoad = run {
            val words = withContext(Dispatchers.IO) {
                if (personal) archive.value.obj("snapshot").rows("vocabulary").map { Word(it.str("term"), it.str("meaning"), it.str("usphone"), it.str("ukphone")) }
                else if (selection != null) assets.dictionary(selection)
                else assets.asset("words.tsv").lineSequence().mapNotNull { line ->
                    val fields = line.split('\t')
                    fields.firstOrNull()?.takeIf { it.isNotBlank() }?.let { Word(it, fields.getOrElse(1) { "" },
                        fields.getOrElse(2) { "" }, fields.getOrElse(3) { "" }) }
                }.toList()
            }
            bookWords.value = words; bookTitle.value = if (personal) "个人生词本" else selection?.name ?: "核心词表"
            book.value = selection?.id ?: "wordbook"
        }
    }
    fun review(word: Word, known: Boolean, strokes: Int = 0, errors: Int = 0, dueReview: Boolean = false) {
        run { store.review(word, known, book.value, strokes, errors, dueReview) }
    }
    fun date(value: String) {
        countdown.value = value; prefs.edit().putString("exam-date-${exam.value}", value).apply()
        run { store.setting("exam_date", JsonPrimitive(value)); store.setting("exam_target", JsonPrimitive(if (exam.value == "kaoyan") "kaoyan1" else exam.value)) }
    }
    fun goal(value: Int) { goal.value = value; prefs.edit().putInt("daily-goal", value).apply(); run { store.setting("daily_goal", JsonPrimitive(value)) } }
    fun appearance(palette: String = theme.value, scheme: String = mode.value, size: Float = scale.value) {
        theme.value = palette; mode.value = scheme; scale.value = size
        prefs.edit().putString("palette", palette).putString("appearance", scheme).putFloat("reading-scale", size).apply()
        run {
            store.setting("theme_mode", JsonPrimitive(scheme))
            store.setting("reading_scale", JsonPrimitive(if (size <= .9f) "compact" else if (size >= 1.15f) "large" else "normal"))
        }
    }
    fun audioBase(value: String) {
        if (value.isNotBlank() && runCatching { Sources.https(value.trim()).query == null }.getOrDefault(false).not()) {
            messages.tryEmit("请输入不含凭证和参数的 HTTPS 目录。"); return
        }
        audioBase.value = value.trim(); prefs.edit().putString("audio-base", audioBase.value).apply(); resolveAudio()
    }
    fun export(uri: Uri, passphrase: String) { run {
        val data = store.wire(store.snapshot())
        withContext(Dispatchers.IO) {
            val encrypted = Crypto.encrypt(data, passphrase)
            (resolver.openOutputStream(uri, "wt") ?: error("无法写入备份。")).use { it.write(Crypto.bytes(encrypted, Crypto.BACKUP_LIMIT)) }
        }
        messages.tryEmit("备份已保存。")
    } }
    fun import(uri: Uri, passphrase: String) { run {
        val data = withContext(Dispatchers.IO) {
            val buffer = ByteArrayOutputStream()
            (resolver.openInputStream(uri) ?: error("无法打开备份。")).use { it.copyBounded(buffer, Crypto.BACKUP_LIMIT.toLong()) }
            Crypto.decrypt(Crypto.parse(buffer.toByteArray()), passphrase)
        }
        store.merge(data); messages.tryEmit("学习记录已合并。")
    } }
    fun sync(mode: String, target: String, user: String, token: String, passphrase: String) {
        if (loading.value) return
        if (passphrase.isBlank()) { messages.tryEmit("请填写与其他设备相同的同步口令。"); return }
        loading.value = true
        run {
            try {
                val provider = if (mode == "gist") GitHubGist(token, target) else WebDav(target, user, token)
                val remote = withContext(Dispatchers.IO) { provider.pull() }
                if (remote.payload != null) store.merge(withContext(Dispatchers.Default) {
                    Crypto.decrypt(remote.payload, passphrase, Crypto.CLOUD_LIMIT)
                })
                val merged = store.wire(store.snapshot())
                val locator = withContext(Dispatchers.IO) {
                    provider.push(Crypto.encrypt(merged, passphrase, Crypto.CLOUD_LIMIT), remote)
                }
                if (mode == "gist" && locator.isNotBlank()) { gist.value = locator; prefs.edit().putString("gist", locator).apply() }
                messages.tryEmit("加密同步完成。")
            } finally { loading.value = false }
        }
    }
}
