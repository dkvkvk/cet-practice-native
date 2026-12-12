package io.github.dkvkvk.verbafolio.data

import android.content.Context
import io.github.dkvkvk.verbafolio.domain.*
import kotlinx.serialization.json.*
import java.io.File

/** Pages publishes static JSON. Only data enters the same model used by SQLite. */
internal object PaperJson {
    private val keyPattern = Regex("[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
    private val figure = Regex("""\./content/images/([A-Za-z0-9_.-]+\.(?:png|jpe?g|gif|webp))""", RegexOption.IGNORE_CASE)

    fun catalog(source: String): List<PaperHeader> = Json.parseToJsonElement(source).jsonArray.map {
        val row = it.jsonObject
        val key = row.str("paper_key")
        val exam = row.str("exam")
        require(keyPattern.matches(key) && exam in setOf("cet4", "cet6", "kaoyan"))
        PaperHeader(0, key, exam, row.str("title"), row.str("audio").ifBlank { null }, row.num("count").toInt())
    }.also { require(it.distinctBy(PaperHeader::key).size == it.size && it.isNotEmpty()) }

    private fun images(items: List<JsonElement>) = items.map {
        requireNotNull(figure.matchEntire(it.jsonPrimitive.content)).groupValues[1]
    }.distinct()

    fun parse(header: PaperHeader, raw: String): Paper {
        val row = Json.parseToJsonElement(raw).jsonObject
        require(row.str("paper_key") == header.key && row.str("exam") == header.exam)
        val text = row.str("passage")
        val questions = row.rows("questions") + row.rows("tasks")
        val groups = questions.groupBy { it.str("section_id") }
        val parts = row.rows("sections").map { section ->
            val id = section.str("id")
            val type = section.str("type")
            val passages = section.items("passages").map {
                val bounds = it.jsonArray
                val start = bounds[0].jsonPrimitive.int
                val end = bounds[1].jsonPrimitive.int
                val visible = bounds.getOrNull(3)?.jsonPrimitive?.int ?: end
                require(start in 0..visible && visible in start..end && end <= text.length)
                Passage(text.substring(start, visible), start, images(bounds[2].jsonArray))
            }
            val items = groups.getValue(id).map { q ->
                val task = type in setOf("writing", "translation")
                val options = q.items("options").map {
                    val value = it.jsonPrimitive.content
                    require(value.first() in 'A'..'Z' && value.getOrNull(1) == '.')
                    Option(value.take(1), value.drop(2).trim())
                }
                val answer = q.str("answer")
                require(task || options.any { it.key == answer })
                Question(q.str("uid"), q.num("q_no").toInt(), type, id,
                    if (task) q.str("type").replace("writing", "essay") else q.str("qtype"),
                    q.str(if (task) "prompt" else "stem"), if (task) null else answer,
                    q.str(if (task) "reference" else "explanation"), options, images(q.items("images")))
            }.sortedBy { it.number }
            Part(id, type, section.str("title"), items, passages)
        }
        val all = parts.flatMap(Part::items)
        require(all.isNotEmpty() && all.size == questions.size && all.distinctBy(Question::uid).size == all.size)
        require(header.count == 0 || header.count == all.size) { "试卷内容不完整。" }
        require(all.all { it.uid.isNotBlank() } && parts.distinctBy(Part::id).size == parts.size)
        return Paper(header.copy(audio = row.str("listening_file").ifBlank { header.audio }), parts, row.str("transcript"))
    }
}

class PaperRepository(context: Context, private val assets: Assets) {
    val bank = PaperBank(context)
    private val cache = File(context.filesDir, "papers-sections-1")
    val catalog by lazy { PaperJson.catalog(assets.asset("papers-index.json")) }
    private val byKey by lazy { catalog.associateBy(PaperHeader::key) }
    fun header(key: String) = byKey[key]
    fun list(exam: String) = catalog.filter { it.exam == exam }
    private fun paperFile(header: PaperHeader) = File(cache, header.key + ".json")
    fun figure(name: String): File? {
        require(Regex("[A-Za-z0-9_.-]+\\.(?:png|jpe?g|gif|webp)", RegexOption.IGNORE_CASE).matches(name))
        return bank.image(name) ?: File(cache, name).takeIf { it.isFile }
    }
    fun size() = cache.listFiles().orEmpty().sumOf { it.length() }
    fun cachedKeys(): Set<String> = if (bank.ready) byKey.keys else catalog.filter {
        File(cache, it.key + ".ready").exists() && paperFile(it).exists()
    }.mapTo(mutableSetOf(), PaperHeader::key)

    fun open(key: String): Paper {
        val header = header(key) ?: error("找不到对应试卷。")
        if (bank.ready) {
            val local = bank.list(header.exam).find { it.key == key }
            if (local != null) return bank.paper(local)
        }
        val file = paperFile(header)
        val existing = if (file.isFile) runCatching { PaperJson.parse(header, file.readText()) }.getOrNull() else null
        if (existing != null) return existing
        File(cache, header.key + ".ready").delete()
        val bytes = assets.read(Sources.PAGES + "content/papers/$key.json?v=sections-1", 2 * 1024 * 1024)
        val paper = PaperJson.parse(header, bytes.decodeToString())
        cache.mkdirs()
        Assets.writeAtomic(file, bytes)
        return paper
    }

    fun cacheFigures(paper: Paper) {
        if (bank.ready) return
        val names = paper.parts.flatMap { part ->
            part.passages.flatMap(Passage::images) + part.items.flatMap(Question::images)
        }.distinct()
        for (name in names) {
            val file = File(cache, name)
            if (file.isFile && file.length() in 16..5L*1024*1024 && validFigure(file.readBytes())) continue
            File(cache, paper.header.key + ".ready").delete()
            file.delete()
            val bytes = assets.read(Sources.PAGES + "content/images/$name", 5 * 1024 * 1024)
            require(validFigure(bytes)) { "题图下载不完整，点图重试。" }
            cache.mkdirs()
            Assets.writeAtomic(file, bytes)
        }
        if (paperFile(paper.header).isFile) File(cache, paper.header.key + ".ready").createNewFile()
    }

    private fun validFigure(bytes: ByteArray): Boolean {
        if (bytes.size < 16) return false
        val options = android.graphics.BitmapFactory.Options().apply { inJustDecodeBounds = true }
        android.graphics.BitmapFactory.decodeByteArray(bytes, 0, bytes.size, options)
        return options.outMimeType in setOf("image/jpeg", "image/png", "image/gif", "image/webp") &&
            options.outWidth in 1..10000 && options.outHeight in 1..10000 && options.outWidth.toLong() * options.outHeight <= 24_000_000
    }

    fun clearSingles() { cache.deleteRecursively() }
}
