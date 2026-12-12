package io.github.dkvkvk.verbafolio.ui

import android.content.Context
import android.net.Uri
import io.github.dkvkvk.verbafolio.data.*
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.*
import java.io.File

class LibraryState(
    private val scope: CoroutineScope,
    context: Context,
    private val assets: Assets,
    private val papers: PaperRepository,
    private val notify: (String) -> Unit
) {
    private val queue = OfflineQueue(context)
    private val resolver = context.contentResolver
    val transfers = queue.transfers.stateIn(scope, SharingStarted.Eagerly, emptyMap())
    val resources = MutableStateFlow<List<Resource>>(emptyList())
    val available = MutableStateFlow<Set<String>>(emptySet())
    val singlesSize = MutableStateFlow(0L)
    val voiceSize = MutableStateFlow(0L)
    private var refreshJob: Job? = null

    init {
        refresh()
        scope.launch {
            transfers.map { updates -> updates.filterValues { !it.active } }.distinctUntilChanged().collect { refresh() }
        }
    }

    fun refresh() {
        refreshJob?.cancel()
        refreshJob = scope.launch {
            val snapshot = withContext(Dispatchers.IO) {
                val bank = papers.bank
                val entries = buildList {
                    add(Resource(BANK, "全部真题与题图", Assets.BANK_SIZE, if (bank.ready) bank.size() else 0, assets.bankPartial()))
                    assets.books.forEach {
                        add(Resource("book:" + it.id, it.name, it.bytes, assets.dictionaryFile(it).length()))
                    }
                    val tracks = assets.manifest.tracks
                    val titles = papers.catalog.filter { it.audio != null }.groupBy { tracks[it.audio]?.filename }
                    tracks.values.distinctBy { it.filename }.sortedWith(compareByDescending<Track> {
                        it.filename.substring(5, 12)
                    }.thenBy { it.filename }).forEach {
                        val related = titles[it.filename].orEmpty()
                        val name = related.firstOrNull()?.title ?: "听力录音"
                        val label = if (related.size > 1) name + " 等 " + related.size + " 套共用" else name
                        val partial = File(assets.audioFile(it).path + ".part").length().coerceAtMost(it.bytes)
                        add(Resource(it.filename, label, it.bytes, assets.cachedAudio(it)?.length() ?: 0, partial))
                    }
                }
                val available = papers.cachedKeys()
                val sizes = papers.size() to assets.voices().sumOf(File::length)
                Triple(entries, available, sizes)
            }
            resources.value = snapshot.first
            available.value = snapshot.second
            singlesSize.value = snapshot.third.first
            voiceSize.value = snapshot.third.second
        }
    }

    fun download(items: List<Resource>, wifi: Boolean = false) {
        items.filterNot(Resource::ready).filterNot { transfers.value[it.id]?.active == true }
            .distinctBy(Resource::id).forEach { queue.enqueue(it, wifi) }
    }

    fun import(uri: Uri) {
        runCatching { resolver.takePersistableUriPermission(uri, android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION) }
        queue.enqueue(Resource(BANK, "全部真题与题图", Assets.BANK_SIZE), false, uri)
    }

    fun pause(id: String) = queue.pause(id)

    fun clear(ids: Set<String>) {
        scope.launch {
            try {
                withContext(Dispatchers.IO) {
                    check(ids.none { transfers.value[it]?.active == true }) { "请先暂停正在下载的素材。" }
                    if ("singles" in ids) papers.clearSingles()
                    if ("voices" in ids) assets.voices().forEach { it.delete() }
                    if (BANK in ids) {
                        papers.bank.clear()
                        remove(assets.bankFile)
                    }
                    assets.books.filter { "book:" + it.id in ids }.forEach { remove(assets.dictionaryFile(it)) }
                    assets.manifest.tracks.values.filter { it.filename in ids }.forEach { remove(assets.audioFile(it)) }
                }
                notify("离线素材已清理，学习记录已保留。")
            } catch (failure: Exception) {
                notify(failure.message ?: "清理失败，请重试。")
            } finally { refresh() }
        }
    }

    private fun remove(file: File) {
        for (item in listOf(file, File(file.path + ".part"))) {
            check(!item.exists() || item.delete()) { "素材正在使用，请稍后再试。" }
        }
    }
}
