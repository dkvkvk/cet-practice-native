package io.github.dkvkvk.verbafolio.domain

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.*
import kotlin.math.abs
import kotlin.math.roundToLong

@Serializable
data class AudioCue(val from: Int, val to: Int, val start: Double) {
    val millis get() = (start * 1000).roundToLong()
    val label get() = if (from == to) "$from" else "$from–$to"
}

object Listening {
    private val parser = Json { ignoreUnknownKeys = true }
    private val words = Regex("[a-z0-9]+(?:'[a-z0-9]+)*")
    private val breaks = Regex("""(?<=[?!.])\s+(?=[A-Z"“])|\n+""")
    private val abbreviation = Regex("""\b(?:Mr|Mrs|Ms|Dr|Prof|St|[A-Z])\.$""")

    // Published timing is per group of questions. Never infer sentence timings from text length.
    fun cues(raw: String, paper: String, seconds: Double): List<AudioCue> = runCatching {
        val source = parser.parseToJsonElement(raw).jsonObject.obj(paper)
        if (abs(source.num("duration") - seconds) > 1.5) return emptyList()
        val list = parser.decodeFromJsonElement<List<AudioCue>>(source.getValue("cues"))
        require(list.all { it.from in 1..25 && it.to in it.from..25 && it.start >= 0 && it.start < seconds })
        require(list.zipWithNext().all { (prior, next) -> prior.to < next.from && prior.start < next.start })
        list
    }.getOrDefault(emptyList())

    fun lines(text: String): List<String> = buildList {
        for (line in breaks.split(text.replace("\r", ""))) {
            val item = line.trim()
            if (item.isEmpty()) continue
            if (isNotEmpty() && abbreviation.containsMatchIn(last())) this[lastIndex] = last() + " " + item
            else add(item)
        }
    }

    fun tokens(value: String) = words.findAll(value.lowercase().replace('’', '\'')).map { it.value }.take(240).toList()
    fun dictation(expected: String, typed: String) = Difference.compare(tokens(expected), tokens(typed))
    fun spelling(expected: String, typed: String): Difference {
        fun letters(value: String) = Practice.wordKey(value).take(160).map { it.toString() }
        return Difference.compare(letters(expected), letters(typed))
    }
}

// Minimal edit alignment also handles a skipped word or letter without shifting the remaining feedback.
data class Edit(val expected: String, val actual: String) {
    val matches get() = expected == actual
}
data class Difference(val edits: List<Edit>) {
    val errors get() = edits.count { !it.matches }
    val percent get() = if (edits.isEmpty()) 0 else 100 * (edits.size - errors) / edits.size
    val missed get() = edits.filter { !it.matches && it.expected.isNotBlank() }.map { it.expected }.distinct()

    companion object {
        fun compare(reference: List<String>, entered: List<String>): Difference {
            val m = reference.size
            val n = entered.size
            val distance = Array(m + 1) { i -> IntArray(n + 1) { j -> i + j } }
            for (i in 1..m) for (j in 1..n) {
                distance[i][j] = if (reference[i - 1] == entered[j - 1]) distance[i - 1][j - 1]
                else 1 + minOf(distance[i - 1][j], distance[i][j - 1], distance[i - 1][j - 1])
            }
            val result = mutableListOf<Edit>()
            var i = m
            var j = n
            while (i > 0 || j > 0) {
                when {
                    i > 0 && j > 0 && (reference[i - 1] == entered[j - 1] || distance[i][j] == distance[i - 1][j - 1] + 1) ->
                        result.add(Edit(reference[--i], entered[--j]))
                    i > 0 && distance[i][j] == distance[i - 1][j] + 1 -> result.add(Edit(reference[--i], ""))
                    else -> result.add(Edit("", entered[--j]))
                }
            }
            return Difference(result.asReversed())
        }
    }
}
