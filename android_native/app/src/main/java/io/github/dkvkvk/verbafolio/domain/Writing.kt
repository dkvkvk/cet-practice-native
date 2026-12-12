package io.github.dkvkvk.verbafolio.domain

import kotlinx.serialization.json.*
import kotlin.math.ceil

object Writing {
    private val word = Regex("[a-zA-Z]+(?:['’-][a-zA-Z]+)*")
    data class Report(val count: Int, val target: IntRange?, val summary: String, val notes: List<String>)
    fun check(text: String, task: JsonObject, guide: JsonObject): Report {
        val tokens = word.findAll(text.lowercase()).map { it.value }.toList()
        val lengths = text.split(Regex("[.!?。！？]+")).filter { it.isNotBlank() }.map { word.findAll(it).count() }
        val n = tokens.size
        val ref = word.findAll(task.str("reference")).count()
        val target = when {
            task.str("type") == "translation" -> if (ref > 0) (ref * .8).toInt()..ceil(ref * 1.2).toInt() else null
            task.str("taskType") == "small" -> 100..100
            task.str("exam") == "kaoyan" -> 160..200
            task.str("exam") == "cet4" -> 120..180
            else -> 150..200
        }
        val stop = guide.items("stop").map { it.jsonPrimitive.content }.toSet()
        val notes = buildList {
            tokens.filterNot { it in stop }.groupingBy { it }.eachCount().forEach { (term, count) ->
                if (count >= 3 && count * 40 >= n) add("$term 重复 $count 次，试试 " + guide.obj("replace").str(term).ifBlank { "同义改写或代词" })
            }
            if (lengths.count { it in 1..5 } * 2 > lengths.size) add("短句偏多，可合并相关信息")
            if (lengths.count { it > 30 } * 3 > lengths.size) add("长句偏多，尝试拆分")
            if (Regex("[a-zA-Z][,.!?;:][a-zA-Z]|\\s+[,.;!?]").containsMatchIn(text)) add("检查标点前后的空格")
            if (Regex("(^|[.!?])\\s*[a-z]").containsMatchIn(text)) add("句首请大写")
        }
        val paragraphs = text.lines().count { it.isNotBlank() }
        val average = "%.1f".format(java.util.Locale.ROOT, n.toDouble() / lengths.size.coerceAtLeast(1))
        return Report(n, target, "$n 词 · $paragraphs 段 · " + lengths.size + " 句 · 平均 $average 词/句", notes)
    }

    fun stats(records: JsonObject): String {
        val rows = records.rows("compositions").filter { it.str("draft").isNotBlank() }
        val scores = rows.filter { it.containsKey("selfScore") }.sortedByDescending { it.num("updated_at") }.take(10)
        val mean = if (scores.isEmpty()) "—" else "%.1f".format(scores.map { it.num("selfScore") }.average())
        val total = rows.sumOf { word.findAll(it.str("draft")).count() }
        return "写译 " + rows.size + " 篇 · 近十篇均分 $mean · 累计 $total 词"
    }

    fun diff(left: String, right: String): String {
        fun tokens(s: String) = Regex("\\S+").findAll(s).map { it.value }.toList()
        fun lengths(a: List<String>, b: List<String>): IntArray {
            val d = IntArray(b.size + 1)
            for (term in a) {
                var last = 0
                for ((i, other) in b.withIndex()) {
                    val v = d[i+1]
                    d[i+1] = if (other == term) last + 1 else maxOf(v, d[i])
                    last = v
                }
            }
            return d
        }
        fun walk(a: List<String>, b: List<String>): List<String> {
            if (a.isEmpty()) return b.map { "+$it" }
            if (b.isEmpty()) return a.map { "−$it" }
            if (a.size == 1) {
                val j = b.indexOf(a.first())
                return if (j < 0) listOf("−" + a.first()) + walk(emptyList(), b)
                    else b.mapIndexed { i, w -> if (i == j) w else "+$w" }
            }
            val mid = a.size / 2
            val l = lengths(a.take(mid), b)
            val r = lengths(a.drop(mid).asReversed(), b.asReversed())
            val k = (0..b.size).maxBy { l[it] + r[b.size-it] }
            return walk(a.take(mid), b.take(k)) + walk(a.drop(mid), b.drop(k))
        }
        return walk(tokens(left), tokens(right)).joinToString(" ")
    }
}
