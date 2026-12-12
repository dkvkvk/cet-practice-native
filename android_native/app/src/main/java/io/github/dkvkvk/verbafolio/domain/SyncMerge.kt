package io.github.dkvkvk.verbafolio.domain

import kotlinx.serialization.json.*
import java.time.Instant
import java.time.LocalDateTime
import java.time.ZoneOffset
import kotlin.math.max

object SyncMerge {
    const val FORMAT = "verba-folio-sync-1"
    const val SNAPSHOT = "cet-lan-snapshot-1"
    private const val ARCHIVE = "archived"
    private const val MAX_COUNT = 1_000_000_000L
    private val recordFields = listOf("attempts", "bookmarks", "notes", "mastery", "compositions", "highlights")
    private val nativeFields = listOf("wrong_book", "favorites", "notes", "text_marks", "manual_fixes")
    val empty: JsonObject = buildJsonObject {
        put("format", FORMAT)
        putJsonObject("snapshot") { put("format", SNAPSHOT); put("study", JsonNull); put("vocabulary", JsonArray(emptyList())) }
        putJsonObject("web_records") { recordFields.forEach { put(it, JsonArray(emptyList())) } }
    }

    private fun compare(first: JsonElement?, second: JsonElement?): Int {
        if (first == second) return 0
        if (first == null) return -1
        if (second == null) return 1
        val a = first as? JsonPrimitive
        val b = second as? JsonPrimitive
        if (a != null && b != null && !a.isString && !b.isString) {
            if (a.doubleOrNull != null && b.doubleOrNull != null) return a.double.compareTo(b.double)
            if (a.booleanOrNull != null && b.booleanOrNull != null) return a.boolean.compareTo(b.boolean)
        }
        return (a?.content ?: first.toString()).compareTo(b?.content ?: second.toString())
    }
    private fun compareRank(a: List<JsonElement?>, b: List<JsonElement?>) =
        a.indices.firstNotNullOfOrNull { compare(a[it], b[it]).takeIf { order -> order != 0 } } ?: 0
    private fun newer(a: JsonObject?, b: JsonObject?, vararg fields: String): JsonObject =
        if (a == null) b ?: JsonObject(emptyMap())
        else if (b != null && compareRank(fields.map(b::get), fields.map(a::get)) > 0) b else a
    private fun union(a: JsonObject, b: JsonObject) = (a.keys + b.keys).sorted()
    private fun id(vararg values: JsonElement?) = JsonArray(values.map { it ?: JsonNull }).toString()
    private fun mergeRows(a: List<JsonObject>, b: List<JsonObject>, key: (JsonObject) -> String,
        resolve: (JsonObject, JsonObject) -> JsonObject): List<JsonObject> {
        val rows = linkedMapOf<String, JsonObject>()
        for (row in a + b) {
            val k = key(row)
            rows[k] = rows[k]?.let { resolve(it, row) } ?: row
        }
        return rows.values.toList()
    }
    private fun tupleWinner(a: JsonObject, b: JsonObject, rank: (JsonObject) -> List<JsonElement?>) =
        if (compareRank(rank(b), rank(a)) > 0) b else a
    private fun stamp(row: JsonObject) = sequenceOf("updated_at", "reviewed_at", "submitted_at")
        .map { row.num(it) }.firstOrNull { it != 0.0 } ?: 0.0
    private fun lww(a: JsonObject, b: JsonObject) = if (stamp(b) >= stamp(a)) JsonObject(a + b) else a
    private fun compareNativeTime(value: String): Long = runCatching { Instant.parse(value).toEpochMilli() }.getOrElse {
        runCatching { LocalDateTime.parse(value.replace(' ', 'T')).toInstant(ZoneOffset.UTC).toEpochMilli() }.getOrDefault(0)
    }

    private fun mergeNative(a: JsonObject?, b: JsonObject?): JsonElement {
        if (a?.str("format") != "cet6-backup" || b?.str("format") != "cet6-backup") return b ?: a ?: JsonNull
        val sets = listOf(a, b)
        fun sessionKey(row: JsonObject) = row.str("session_key").ifBlank {
            id(row["paper_key"], row["started_at"], row["mode"], row["scope_json"], row["answers_json"])
        }
        fun time(row: JsonObject, fallback: String) = compareNativeTime(row.str("updated_at").ifBlank { row.str(fallback) })
        fun sessionRank(row: JsonObject) = listOf(JsonPrimitive(row.str("submitted_at").isNotBlank()),
            JsonPrimitive(compareNativeTime(row.str("submitted_at").ifBlank { row.str("updated_at") })), JsonPrimitive(row.num("state_revision")))
        val sessions = mergeRows(a.rows("sessions"), b.rows("sessions"), ::sessionKey) { left, right ->
            tupleWinner(left, right, ::sessionRank)
        }
        val indexes = sessions.mapIndexed { i, row -> sessionKey(row) to JsonPrimitive(i + 1) }.toMap()
        val cross = sets.map { study -> study.rows("sessions").associate { it.str("id") to sessionKey(it) } }
        return buildJsonObject {
            (a + b).forEach(::put)
            put("sessions", JsonArray(sessions.map { JsonObject(it + ("id" to indexes.getValue(sessionKey(it)))) }))
            for (table in nativeFields) {
                val rows = sets.mapIndexed { i, study -> study.rows(table).map { row ->
                    if (table != "wrong_book") row else JsonObject(row + mapOf(
                        "session_id" to (indexes[cross[i][row.str("session_id")]] ?: JsonNull),
                        "first_wrong_at" to (row["first_wrong_at"] ?: JsonNull), "last_wrong_at" to (row["last_wrong_at"] ?: JsonNull)))
                } }
                val merged = mergeRows(rows[0], rows[1], { row ->
                    when (table) {
                        "manual_fixes" -> id(row["uid"], row["field"])
                        "text_marks" -> id(row["uid"], row["paper_key"], row["text"], row["created_at"])
                        else -> row.str("uid")
                    }
                }) { left, right ->
                    if (table == "wrong_book") {
                        val winner = if (time(right, "last_wrong_at") > time(left, "last_wrong_at")) right else left
                        val last = if (compareNativeTime(right.str("last_wrong_at")) > compareNativeTime(left.str("last_wrong_at"))) right else left
                        val first = listOf(left.str("first_wrong_at"), right.str("first_wrong_at")).filter(String::isNotEmpty).minOrNull()
                        JsonObject(winner + mapOf("session_id" to last.getValue("session_id"), "last_wrong_at" to last.getValue("last_wrong_at"),
                            "first_wrong_at" to (first?.let(::JsonPrimitive) ?: JsonNull),
                            "wrong_count" to JsonPrimitive(max(left.num("wrong_count"), right.num("wrong_count")).toLong())))
                    } else if (time(right, "created_at") > time(left, "created_at")) right else left
                }
                put(table, JsonArray(if (table == "text_marks") merged.mapIndexed { index, row ->
                    JsonObject(row + ("id" to JsonPrimitive(index + 1)))
                } else merged))
            }
        }
    }

    private fun counts(a: JsonObject, b: JsonObject, sum: Boolean): JsonObject = buildJsonObject {
        for (key in union(a, b).filter { it != "members" }.take(512)) {
            val value = if (key == "letters") counts(a.obj(key), b.obj(key), sum)
                else JsonPrimitive((if (sum) a.num(key) + b.num(key) else max(a.num(key), b.num(key))).toLong().coerceIn(0, MAX_COUNT))
            put(key, value)
        }
    }

    private fun replicas(a: JsonObject, b: JsonObject): JsonObject {
        fun flatten(input: JsonObject, other: JsonObject): JsonObject {
            val plain = input.filterKeys { it != ARCHIVE }.toMutableMap()
            val bucket = input.obj(ARCHIVE)
            val members = bucket.obj("members")
            val known = other.obj(ARCHIVE).obj("members")
            if (members.isNotEmpty()) plain.putAll(members)
            else if (bucket.isNotEmpty() && known.isNotEmpty()) {
                val totals = known.values.filterIsInstance<JsonObject>().fold(JsonObject(emptyMap())) { x, y -> counts(x, y, true) }
                val excess = buildJsonObject {
                    for ((key, item) in bucket) {
                        if (item is JsonObject) {
                            val remaining = item.keys.associateWith { (item.num(it) - totals.obj(key).num(it)).toLong() }
                                .filterValues { it > 0 }.mapValues { JsonPrimitive(it.value) }
                            if (remaining.isNotEmpty()) put(key, JsonObject(remaining))
                        } else {
                            val remaining = (bucket.num(key) - totals.num(key)).toLong()
                            if (remaining > 0) put(key, remaining)
                        }
                    }
                }
                if (excess.isNotEmpty()) plain[ARCHIVE] = counts(known.obj(ARCHIVE), excess, true)
            } else if (bucket.isNotEmpty()) plain[ARCHIVE] = bucket
            return JsonObject(plain)
        }
        val first = flatten(a, b)
        val second = flatten(b, a)
        val all = union(first, second).associateWith { counts(first.obj(it), second.obj(it), false) }
        if (all.size <= 32 && ARCHIVE !in all) return JsonObject(all)
        val active = all.keys.filter { it != ARCHIVE }.take(31).toSet()
        val members = all.filterKeys { it !in active }
        val totals = members.values.fold(JsonObject(emptyMap())) { x, y -> counts(x, y, true) }
        val archive = if (members.keys.any { it != ARCHIVE }) JsonObject(totals + ("members" to JsonObject(members))) else totals
        return JsonObject(all.filterKeys { it in active } + (ARCHIVE to archive))
    }

    private fun progress(a: JsonObject, b: JsonObject) = buildJsonObject {
        putJsonObject("book_progress") {
            val first = a.obj("book_progress")
            val second = b.obj("book_progress")
            for (book in union(first, second).take(256)) putJsonObject(book) {
                val x = first.obj(book); val y = second.obj(book)
                val chapter = newer(x.takeIf { it.num("chapter") > 0 }, y.takeIf { it.num("chapter") > 0 }, "chapter_at", "chapter")
                chapter["chapter"]?.let { put("chapter", it); put("chapter_at", chapter["chapter_at"] ?: JsonPrimitive(0)) }
                val local = newer(x["local"] as? JsonObject, y["local"] as? JsonObject, "at", "name", "length")
                if (local.isNotEmpty()) put("local", local)
                val learned = (x.items("learned") + y.items("learned")).distinct().sortedBy { it.toString() }.take(50_000)
                if (learned.isNotEmpty()) put("learned", JsonArray(learned))
                val one = x.obj("wrong"); val two = y.obj("wrong")
                if (one.isNotEmpty() || two.isNotEmpty()) put("wrong", JsonObject(
                    union(one, two).take(50_000).associateWith { replicas(one.obj(it), two.obj(it)) }))
            }
        }
        val x = a.obj("daily_stats"); val y = b.obj("daily_stats")
        put("daily_stats", JsonObject(union(x, y).takeLast(366).associateWith { replicas(x.obj(it), y.obj(it)) }))
        for (field in listOf("settings", "cleared")) {
            val first = a.obj(field); val second = b.obj(field)
            val merged = JsonObject(union(first, second).associateWith { newer(first[it] as? JsonObject, second[it] as? JsonObject, "at", "value") })
            if (field == "settings" || merged.isNotEmpty()) put(field, merged)
        }
    }

    private fun vocabulary(a: JsonObject, b: JsonObject): JsonArray {
        fun rank(row: JsonObject) = listOf(JsonPrimitive(row.num("updated_at").coerceIn(0.0, 4102444800.0)),
            JsonPrimitive(row.num("due").coerceIn(0.0, 4102444800.0)), JsonPrimitive(row.num("stage").coerceIn(0.0, 4.0)),
            JsonPrimitive(row.str("meaning").isNotEmpty()), JsonPrimitive(row.str("meaning")))
        return JsonArray(mergeRows(a.rows("vocabulary"), b.rows("vocabulary"), { Practice.wordKey(it.str("term")) }) { x, y ->
            val winner = tupleWinner(x, y, ::rank)
            val other = if (winner === x) y else x
            buildJsonObject {
                (other + winner).forEach(::put)
                put("reviewed_at", max(x.num("reviewed_at"), y.num("reviewed_at")))
                if (x["tags"] != null || y["tags"] != null) {
                    fun tags(row: JsonObject) = row.items("tags").filterIsInstance<JsonPrimitive>()
                        .filter { it.isString && it.content.isNotBlank() && it.content.codePointCount(0, it.content.length) <= 24 }
                        .map { JsonPrimitive(it.content.trim()) }.distinct().sortedBy { it.content }.take(12)
                    val first = tags(x); val second = tags(y)
                    val tags = when {
                        x.num("updated_at") > y.num("updated_at") -> first
                        y.num("updated_at") > x.num("updated_at") -> second
                        else -> (first.indices.firstNotNullOfOrNull { index ->
                            compare(first[index], second.getOrNull(index)).takeIf { it != 0 }
                        } ?: first.size.compareTo(second.size)).let { if (it >= 0) first else second }
                    }
                    put("tags", JsonArray(tags))
                }
                val wrong = max(x.num("wrong_count"), y.num("wrong_count")).toLong()
                if (wrong > 0) put("wrong_count", wrong)
                val letters = counts(x.obj("letter_mistakes"), y.obj("letter_mistakes"), false)
                if (letters.isNotEmpty()) put("letter_mistakes", letters)
                val contexts = (winner.rows("contexts").take(24) + other.rows("contexts").take(24))
                    .filter { it.str("paper_key").isNotBlank() && it.str("uid").isNotBlank() && it.str("sentence").isNotBlank() }
                    .distinctBy { id(it["uid"], it["sentence"], it["audio_pos"]) }.take(12)
                if (contexts.isNotEmpty()) put("contexts", JsonArray(contexts))
            }
        }.filter { it.str("term").isNotBlank() })
    }

    fun validate(payload: JsonObject) {
        val format = payload.str("format")
        require(format == FORMAT || format == SNAPSHOT) { "档案格式不受支持。" }
        val snapshot = if (format == FORMAT) payload["snapshot"] as? JsonObject else payload
        require(snapshot != null && snapshot.str("format") == SNAPSHOT && snapshot["vocabulary"] is JsonArray) { "学习快照格式无效。" }
        require(recordFields.all { payload.obj("web_records")[it].let { value ->
            value == null || value is JsonArray && value.all { row -> row is JsonObject }
        } }) { "作答或标注记录格式无效。" }
    }

    fun merge(local: JsonObject, remote: JsonObject): JsonObject {
        validate(local); validate(remote)
        val a = if (local.str("format") == FORMAT) local.obj("snapshot") else local
        val b = if (remote.str("format") == FORMAT) remote.obj("snapshot") else remote
        val x = local.obj("web_records"); val y = remote.obj("web_records")
        return buildJsonObject {
            put("format", FORMAT)
            putJsonObject("snapshot") {
                put("format", SNAPSHOT)
                put("study", mergeNative(a["study"] as? JsonObject, b["study"] as? JsonObject))
                put("vocabulary", vocabulary(a, b))
                val study = progress((a["vocab_study"] as? JsonObject) ?: local.obj("vocab_study"),
                    (b["vocab_study"] as? JsonObject) ?: remote.obj("vocab_study"))
                if (study.values.any { (it as JsonObject).isNotEmpty() }) put("vocab_study", study)
            }
            putJsonObject("web_records") {
                for (field in recordFields) {
                    val rows = mergeRows(x.rows(field), y.rows(field), { row ->
                        when (field) {
                            "attempts" -> id(row["uid"], row["submitted_at"], row["chosen"])
                            "compositions" -> id(row["paper_key"], row["uid"])
                            "highlights" -> id(row["paper_key"], row["id"])
                            "bookmarks" -> row.str("uid").ifBlank { row.str("paper_key") + "::" + row.str("q_no") }
                            else -> row.str("uid").ifBlank { row.str("paper_key") }
                        }
                    }) { previous, next ->
                        when (field) {
                            "mastery" -> newer(previous, next, "updated_at", "resolved")
                            "highlights" -> newer(previous, next, "updated_at", "deleted", "target", "start", "end", "text", "color", "note")
                            "compositions" -> {
                                val winner = tupleWinner(previous, next) { row ->
                                    listOf(row["updated_at"], row["type"], row["draft"], row["ai_feedback"],
                                        JsonPrimitive(row.items("rubric_checks").joinToString(",")), row["completed_at"])
                                }
                                val latest = if (previous.num("completed_at", -1.0) > next.num("completed_at", -1.0)) previous else next
                                latest["completed_at"]?.let { JsonObject(winner + ("completed_at" to it)) } ?: winner
                            }
                            else -> lww(previous, next)
                        }
                    }
                    put(field, JsonArray(when (field) {
                        "mastery" -> rows.sortedBy { it.str("uid") }
                        "highlights" -> rows.sortedWith(compareBy({ it.str("paper_key") }, { it.str("id") }))
                        "compositions" -> rows.sortedWith(compareBy({ it.str("paper_key") }, { it.str("uid") }))
                        else -> rows
                    }))
                }
            }
        }
    }
}
