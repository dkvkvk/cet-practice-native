package io.github.dkvkvk.verbafolio.domain

import java.util.Locale

data class PaperHeader(val id: Long, val key: String, val exam: String, val title: String, val audio: String?, val count: Int = 0)
data class Option(val key: String, val label: String)
data class Question(val uid: String, val number: Int, val section: String, val group: String,
    val type: String, val stem: String, val answer: String?, val explanation: String, val options: List<Option>, val images: List<String> = emptyList())
data class Passage(val text: String, val offset: Int, val images: List<String> = emptyList())
data class Part(val id: String, val type: String, val title: String, val items: List<Question>,
    val passages: List<Passage> = emptyList())
data class Paper(val header: PaperHeader, val parts: List<Part>, val transcript: String)
data class Word(val term: String, val meaning: String, val us: String = "", val uk: String = "")

object Practice {
    private val cetOrder = listOf("writing", "listening", "cloze", "matching", "reading1", "reading2", "translation")
    private val kaoyanOrder = listOf("cloze", "reading1", "reading2", "matching", "translation", "writing")
    private val intervals = listOf(1, 3, 7, 14, 30)
    fun partId(exam: String, section: String, group: String) =
        if (exam == "kaoyan" && section.startsWith("reading") && group.isNotBlank()) "$section-$group" else section

    fun parts(exam: String, questions: List<Question>, materials: Map<String, List<Passage>>): List<Part> {
        val order = if (exam == "kaoyan") kaoyanOrder else cetOrder
        return questions.groupBy { partId(exam, it.section, it.group) }.map { (id, rows) ->
            val section = rows.first().section
            val title = when (section) {
                "writing" -> "写作"
                "listening" -> "听力"
                "cloze" -> if (exam == "kaoyan") "完形填空" else "选词填空"
                "matching" -> if (exam == "kaoyan") "阅读新题型" else "段落匹配"
                "translation" -> "翻译"
                else -> "仔细阅读 " + if (id.contains('_')) id.substringAfterLast('_') else section.takeLast(1)
            }
            Part(id, section, title, rows.sortedBy { it.number }, materials[id].orEmpty())
        }.sortedWith(compareBy({ order.indexOf(it.type).let { i -> if (i < 0) Int.MAX_VALUE else i } }, { it.id }))
    }

    data class Grade(val correct: Int, val total: Int) {
        val percentage get() = if (total == 0) 0 else ((correct * 100.0 / total) + .5).toInt()
    }
    fun grade(items: List<Question>, answers: Map<String, String>): Grade {
        val marked = items.filter { it.options.isNotEmpty() && !it.answer.isNullOrBlank() }
        return Grade(marked.count { answers[it.uid] == it.answer }, marked.size)
    }
    data class Review(val stage: Int, val due: Long)
    fun schedule(stage: Int, known: Boolean, now: Long): Review {
        val current = stage.coerceIn(0, 4)
        return Review(if (known) (current + 1).coerceAtMost(4) else 0,
            now + if (known) intervals[current] * 86400L else 600L)
    }
    fun wordKey(word: String) = word.trim().lowercase(Locale.ROOT)
}
