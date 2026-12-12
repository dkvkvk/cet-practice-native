package io.github.dkvkvk.verbafolio.domain

import kotlinx.serialization.json.*

data class RevisionItem(val record: JsonObject, val mastered: Boolean = false, val errors: Int = 0) {
    val uid = record.str("uid")
    val key = record.str("paper_key").ifEmpty { uid.substringBefore(':') }
    val number = record.str("q_no").ifBlank { uid.substringAfterLast(':').takeIf { it.toIntOrNull() != null }.orEmpty() }
    val section = record.str("section").ifEmpty { uid.split(':').getOrNull(1).orEmpty() }
    val label = when {
        section == "listening" || record.str("target") == "transcript" -> "听力"
        section == "cloze" -> if (key.startsWith("kaoyan")) "完形填空" else "选词填空"
        section == "matching" -> if (key.startsWith("kaoyan")) "阅读新题型" else "段落匹配"
        section.startsWith("reading") -> "仔细阅读"
        section == "writing" -> "写作"
        section == "translation" -> "翻译"
        else -> "真题"
    }
}

object Review {
    private fun JsonObject.on(key: String) = str(key) in listOf("1", "true")
    fun mistakes(archive: JsonObject): List<RevisionItem> {
        val records = archive.obj("web_records")
        val explicit = records.rows("mastery").associate { it.str("uid") to it.on("resolved") }
        val desktop = archive.obj("snapshot").obj("study").rows("wrong_book").associateBy { it.str("uid") }
        val mistakes = records.rows("attempts").filter {
            it.str("chosen").isNotBlank() && if (it.containsKey("is_correct")) !it.on("is_correct")
            else it.str("chosen") != it.str("answer")
        }.groupBy { it.str("uid") }
        return (mistakes.keys + desktop.keys).filter(String::isNotBlank).map { uid ->
            val errors = mistakes[uid].orEmpty()
            val native = desktop[uid]
            val row = errors.maxByOrNull { it.num("submitted_at") } ?: checkNotNull(native)
            val resolved = explicit[uid] ?: native?.on("resolved") ?: false
            RevisionItem(row, resolved, maxOf(1, errors.size, native?.num("wrong_count")?.toInt() ?: 0))
        }.sortedByDescending { it.record.num("submitted_at") }
    }
    fun favorites(archive: JsonObject) = (archive.obj("web_records").rows("bookmarks") +
        archive.obj("snapshot").obj("study").rows("favorites"))
        .filter { !it.on("deleted") }.distinctBy { it.str("uid").ifBlank { it.str("paper_key") + it.str("q_no") } }
        .sortedByDescending { it.num("updated_at") }.map { RevisionItem(it) }
    fun highlights(archive: JsonObject) = archive.obj("web_records").rows("highlights")
        .filterNot { it.on("deleted") }.sortedByDescending { it.num("updated_at") }.map { RevisionItem(it) }
}
