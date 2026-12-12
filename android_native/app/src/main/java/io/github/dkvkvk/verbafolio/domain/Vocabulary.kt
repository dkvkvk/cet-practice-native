package io.github.dkvkvk.verbafolio.domain

import kotlinx.serialization.json.*

internal fun JsonObject.word() = Word(str("term"), str("meaning"), str("usphone"), str("ukphone"))

object Vocabulary {
    const val CHAPTER = 20
    const val CORE = "android-core"
    const val PERSONAL = "wordbook"

    fun queue(snapshot: JsonObject, time: Long): List<Word> = snapshot.rows("vocabulary")
        .filter { it.num("due") <= time && it.str("term").isNotBlank() }
        .sortedBy { it.num("due") }.map { it.word() }

    fun mistakes(snapshot: JsonObject): Set<String> {
        val study = snapshot.obj("vocab_study")
        val cleared = study.obj("cleared")
        val terms = snapshot.rows("vocabulary").filter { it.num("wrong_count") > 0 }
            .mapTo(mutableSetOf()) { Practice.wordKey(it.str("term")) }
        for (book in study.obj("book_progress").values.filterIsInstance<JsonObject>()) {
            book.obj("wrong").forEach { (key, counts) ->
                if (counts is JsonObject && counts.values.filterIsInstance<JsonObject>().any { it.num("count") > 0 }) terms.add(key)
            }
        }
        return terms.filterTo(mutableSetOf()) { cleared.obj(it).str("value") != "true" }
    }

    fun chapter(study: JsonObject, id: String, value: Int, time: Long): JsonObject {
        require(value in 1..1500)
        val books = study.obj("book_progress")
        val prior = books.obj(id)
        if (prior.num("chapter").toInt() == value) return study
        val next = JsonObject(prior + mapOf("chapter" to JsonPrimitive(value),
            "chapter_at" to JsonPrimitive(maxOf(time, prior.num("chapter_at").toLong() + 1))))
        return JsonObject(study + ("book_progress" to JsonObject(books + (id to next))))
    }

    fun mark(study: JsonObject, term: String, mastered: Boolean, time: Long): JsonObject {
        val key = Practice.wordKey(term)
        val cleared = study.obj("cleared")
        val prior = cleared.obj(key)
        if ((prior.str("value") == "true") == mastered) return study
        val row = buildJsonObject {
            put("value", mastered)
            put("at", maxOf(time, prior.num("at").toLong() + 1))
        }
        return JsonObject(study + ("cleared" to JsonObject(cleared + (key to row))))
    }

    fun record(study: JsonObject, term: String, known: Boolean, book: String, replica: String,
               edits: List<Edit>, time: Long): JsonObject {
        val key = Practice.wordKey(term)
        val books = study.obj("book_progress")
        val prior = books.obj(book)
        val data = buildJsonObject {
            prior.forEach(::put)
            if (known && book != PERSONAL) {
                put("learned", JsonArray((prior.items("learned") + JsonPrimitive(key)).distinct()))
            }
            if (!known) {
                val wrong = prior.obj("wrong")
                val devices = wrong.obj(key)
                val ours = devices.obj(replica)
                val letters = ours.obj("letters").toMutableMap()
                for (edit in edits.filterNot(Edit::matches)) {
                    val pair = edit.expected.ifBlank { " " } + ">" + edit.actual.ifBlank { " " }
                    if (!Regex("[ -~]>[ -~]").matches(pair) || pair !in letters && letters.size >= 64) continue
                    val number = (letters[pair] as? JsonPrimitive)?.intOrNull ?: 0
                    letters[pair] = JsonPrimitive(number + 1)
                }
                val counters = buildJsonObject {
                    put("count", ours.num("count").toInt() + 1)
                    if (letters.isNotEmpty()) put("letters", JsonObject(letters))
                }
                put("wrong", JsonObject(wrong + (key to JsonObject(devices + (replica to counters)))))
            }
        }
        val next = JsonObject(study + ("book_progress" to JsonObject(books + (book to data))))
        return if (known) next else mark(next, key, false, time)
    }
}
