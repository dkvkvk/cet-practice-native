package io.github.dkvkvk.verbafolio.data

import android.content.Context
import android.database.Cursor
import android.database.sqlite.SQLiteDatabase

import io.github.dkvkvk.verbafolio.domain.*
import kotlinx.serialization.json.*
import java.io.File
import java.io.InputStream


class PaperBank(context: Context) {
    private val dir = File(context.filesDir, "bank-v1.5.0")
    private val database = File(dir, "cet6.db")
    val ready get() = database.isFile
    fun image(name: String) = File(dir, name).takeIf { imageName.matches(name) && it.isFile }
    fun install(input: InputStream, stageChanged: (String) -> Unit = {}) = synchronized(installLock) {
        input.use {
            if (ready) return@synchronized
            val staging = File(dir, "install")
            staging.deleteRecursively()
            check(staging.mkdirs()) { "无法创建安装目录，请检查存储空间。" }
            try {
                stageChanged("正在解压题库")
                val stage = BankArchive.unpack(it, staging)
                stageChanged("正在检查试卷与题图")
                open(stage).use { db ->
                    db.rawQuery("PRAGMA quick_check(1)", null).use { cursor ->
                        require(cursor.moveToFirst() && cursor.getString(0) == "ok") { "题库损坏，请重新下载。" }
                    }
                    require(db.rows("SELECT exam_type FROM papers GROUP BY exam_type").toSet() == setOf("cet4", "cet6", "kaoyan"))
                    require(db.rows("SELECT count(*) FROM papers").single() == "168" &&
                        db.rows("SELECT count(*) FROM questions").single() == "8341") { "题库版本不匹配，请使用 v1.5.0。" }
                    db.rows("SELECT uid, options_json, analysis_text, group_key FROM questions LIMIT 1")
                    db.rows("SELECT section, content_json FROM section_materials LIMIT 1")
                }
                // The database is the commit marker. Readers cannot see a partly installed bank.
                staging.listFiles().orEmpty().filter { imageName.matches(it.name) }.forEach { file ->
                    Assets.move(file, File(dir, file.name))
                }
                Assets.move(stage, database)
            } finally {
                staging.deleteRecursively()
            }
        }
    }

    fun clear() = synchronized(installLock) {
        check(!database.exists() || database.delete()) { "无法清理题库。" }
        dir.listFiles().orEmpty().filter { imageName.matches(it.name) }.forEach { it.delete() }
    }

    fun size() = dir.listFiles().orEmpty().sumOf { it.length() }

    fun list(exam: String): List<PaperHeader> = if (!ready) emptyList() else open(database).use { db ->
        db.read("SELECT id,paper_key,exam_type,year,month,set_no,audio_path FROM papers WHERE exam_type=? ORDER BY year DESC,month DESC,set_no",
            arrayOf(exam)) {
            val label = when (text(2)) { "cet4" -> "四级"; "cet6" -> "六级"; else -> "考研英语" }
            val title = if (text(2) == "kaoyan") "${getInt(3)} 年 $label${if (getInt(5) == 1) "一" else "二"}"
                else "${getInt(3)} 年 ${getInt(4)} 月$label · 第 ${getInt(5)} 套"
            PaperHeader(getLong(0), text(1), text(2), title, getString(6))
        }
    }

    private data class Material(val section: String, val group: String, val directions: String, val data: JsonObject)
    fun paper(header: PaperHeader): Paper = open(database).use { db ->
        val id = arrayOf(header.id.toString())
        val materials = db.read("SELECT section,group_key,directions,content_json FROM section_materials WHERE paper_id=? ORDER BY section,group_key", id) {
            Material(text(0), text(1), text(2), objectJson(text(3)))
        }
        val questions = db.read("SELECT uid,q_no,section,group_key,qtype,stem,answer,analysis_text,options_json FROM questions WHERE paper_id=? ORDER BY section_order,q_index,id", id) {
            val section = text(2); val group = text(3); val type = text(4)
            val matches = materials.filter { it.section == section }
            val material = matches.find { it.group == group } ?: matches.singleOrNull()
            val content = material?.data ?: JsonObject(emptyMap())
            val supplied = (runCatching { Json.parseToJsonElement(text(8)) }.getOrNull() as? JsonArray).orEmpty().filterIsInstance<JsonObject>()
            val options = supplied.ifEmpty { content.rows("word_bank").ifEmpty { content.rows("shared_options") } }
                .map { Option(it.str("key"), it.str("text")) }
                .ifEmpty { content.rows("paragraphs").map { Option(it.str("label").trim('[', ']'), "对应段落") } }
                .filter { Regex("[A-Z]").matches(it.key) }
            val subjective = type == "essay" || type == "translation"
            Question(text(0), getInt(1), section, group, type, text(5).ifBlank {
                content.str("prompt").ifBlank { if (section == "listening") "听录音后作答。" else "阅读材料后作答。" }
            }, if (subjective) null else getString(6), if (!subjective) text(7) else text(6).ifBlank {
                content.str("model_essay").ifBlank { content.str("reference_translation").ifBlank { text(7) } }
            }, if (subjective) emptyList() else options, if (subjective) images(content) else emptyList())
        }
        val passages = linkedMapOf<String, MutableList<Passage>>()
        val transcript = mutableListOf<String>()
        var length = 0
        for (material in materials) {
            val section = material.section
            val data = material.data
            if (section == "listening") {
                transcript += data.rows("groups").flatMap { it.rows("lines") }.map { it.str("en") }.filter(String::isNotEmpty)
                continue
            }
            if (section in setOf("writing", "translation")) continue
            val parts = mutableListOf(data.str("title"), data.str("passage"), data.str("passage2"))
            parts += data.items("paragraphs").map { item ->
                if (item is JsonObject) "${item.str("label")} ${item.str("text")}".trim() else (item as? JsonPrimitive)?.content.orEmpty()
            }
            val beforeBank = parts.size
            parts += data.rows("word_bank").map { "${it.str("key")}. ${it.str("text")}" }
            val chain = data.items("given_chain").ifEmpty { data.items("chain_structure") }.map { item ->
                if (item is JsonObject) item.str("given").ifBlank { "〔${item.str("question")}〕" }
                else (item as? JsonPrimitive)?.let { if (it.isString) it.content else "〔${it.content}〕" }.orEmpty()
            }
            val entire = prose(material.directions, parts + chain)
            val exposed = if (section == "cloze") prose(material.directions, parts.take(beforeBank) + chain) else entire
            val label = when (section) {
                "reading1", "reading2" -> "阅读"
                "cloze" -> "选词填空 / 完形"
                "matching" -> "匹配"
                else -> section
            }
            val offset = length + (if (length > 0) 2 else 0) + label.length + 2
            if (entire.isNotEmpty()) length = offset + entire.length
            if (exposed.isNotBlank() || images(data).isNotEmpty()) {
                passages.getOrPut(Practice.partId(header.exam, section, material.group)) { mutableListOf() }
                    .add(Passage(exposed, offset, images(data)))
            }
        }
        val shared = if (header.audio == null) db.read("SELECT shared_sources_json FROM papers WHERE id=?", id) {
            objectJson(text(0)).obj("listening").str("source_slug")
        }.firstOrNull().orEmpty() else ""
        val resolved = if (shared.isNotBlank()) db.read("SELECT audio_path FROM papers WHERE exam_type=? AND paper_key=?",
            arrayOf(header.exam, (if (header.exam == "cet4") "cet4-" else "") + shared)) { getString(0) }.firstOrNull() else null
        Paper(header.copy(audio = header.audio ?: resolved), Practice.parts(header.exam, questions, passages), transcript.joinToString("\n"))
    }
    private fun prose(directions: String, parts: List<String>) =
        listOf(directions, parts.filter(String::isNotBlank).distinct().joinToString("\n\n")).filter(String::isNotEmpty).joinToString("\n\n")
    private fun images(content: JsonObject): List<String> =
        (content.rows("source_images").map { it.obj("download").str("file") } + content.str("source_image") +
            content.items("images").map { if (it is JsonObject) it.str("src").ifBlank { it.str("path") } else (it as? JsonPrimitive)?.content.orEmpty() })
            .map { it.replace('\\', '/').substringAfterLast('/') }.filter(imageName::matches).distinct()
    private fun objectJson(raw: String) = if (raw.isBlank()) JsonObject(emptyMap()) else Json.parseToJsonElement(raw).jsonObject
    private fun open(db: File) = SQLiteDatabase.openDatabase(db.path, null, SQLiteDatabase.OPEN_READONLY or SQLiteDatabase.NO_LOCALIZED_COLLATORS)
    private fun Cursor.text(index: Int) = getString(index).orEmpty()
    private fun SQLiteDatabase.rows(sql: String) = read(sql, emptyArray()) { text(0) }
    private fun <T> SQLiteDatabase.read(sql: String, args: Array<String>, map: Cursor.() -> T): List<T> =
        rawQuery(sql, args).use { cursor -> buildList { while (cursor.moveToNext()) add(cursor.map()) } }
    companion object {
        private val installLock = Any()
        private val imageName = Regex("[A-Za-z0-9_.-]+\\.(png|jpe?g|gif|webp)", RegexOption.IGNORE_CASE)
    }
}
