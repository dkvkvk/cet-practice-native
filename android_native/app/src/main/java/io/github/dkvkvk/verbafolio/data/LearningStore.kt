package io.github.dkvkvk.verbafolio.data

import android.content.Context
import androidx.room.*
import io.github.dkvkvk.verbafolio.domain.*
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map
import kotlinx.serialization.json.*
import java.time.LocalDate
import java.util.UUID

@Entity(tableName = "learning_snapshot")
data class SnapshotRow(@PrimaryKey val id: Int = 1, val payload: String)

@Dao
interface SnapshotDao {
    @Query("SELECT * FROM learning_snapshot WHERE id=1") fun observe(): Flow<SnapshotRow?>
    @Query("SELECT * FROM learning_snapshot WHERE id=1") suspend fun read(): SnapshotRow?
    @Insert(onConflict = OnConflictStrategy.REPLACE) suspend fun write(row: SnapshotRow)
}

@Database(entities = [SnapshotRow::class], version = 1, exportSchema = false)
abstract class LearningDatabase : RoomDatabase() { abstract fun snapshots(): SnapshotDao }

class LearningStore(context: Context) {
    private val database = Room.databaseBuilder(context, LearningDatabase::class.java, "folio-learning.db").build()
    private val dao = database.snapshots()
    val prefs = context.getSharedPreferences("folio", Context.MODE_PRIVATE)
    private val device = prefs.getString("replica", null) ?: ("a-" + UUID.randomUUID().toString().replace("-", "").take(22))
        .also { prefs.edit().putString("replica", it).apply() }
    val data = dao.observe().map(::decode)
    private fun decode(row: SnapshotRow?) = row?.let { Json.parseToJsonElement(it.payload).jsonObject } ?: SyncMerge.empty
    suspend fun snapshot() = decode(dao.read())
    private suspend fun mutate(change: (JsonObject) -> JsonObject) = database.withTransaction {
        val updated = change(decode(dao.read()))
        dao.write(SnapshotRow(payload = updated.toString()))
        updated
    }
    suspend fun merge(other: JsonObject) = mutate { SyncMerge.merge(it, other) }
    fun wire(payload: JsonObject) = JsonObject(payload + mapOf(
        "lan_format" to JsonPrimitive(SyncMerge.SNAPSHOT), "client" to JsonPrimitive("android"),
        "version" to JsonPrimitive("0.1.0"), "user" to JsonPrimitive(""), "updated_at" to JsonPrimitive(System.currentTimeMillis() / 1000)))

    suspend fun answer(paper: String, question: Question, choice: String) = append("attempts", buildJsonObject {
        put("uid", question.uid); put("paper_key", paper); put("q_no", question.number)
        put("chosen", choice); put("answer", question.answer.orEmpty()); put("is_correct", if (choice == question.answer) 1 else 0)
        put("submitted_at", stamp())
    })
    suspend fun mastery(uid: String, resolved: Boolean) = append("mastery", buildJsonObject {
        put("uid", uid); put("resolved", resolved); put("updated_at", stamp())
    }, "uid")
    suspend fun draft(paper: String, question: Question, text: String, rubric: Set<Int>, completed: Boolean) = mutate { payload ->
        val previous = payload.obj("web_records").rows("compositions").firstOrNull { it.str("uid") == question.uid }
        val row = buildJsonObject {
            put("uid", question.uid); put("paper_key", paper); put("type", question.section)
            put("draft", text); put("ai_feedback", ""); put("updated_at", stamp())
            put("rubric_checks", JsonArray(rubric.sorted().map(::JsonPrimitive)))
            if (completed) put("completed_at", stamp()) else previous?.get("completed_at")?.let { put("completed_at", it) }
        }
        withRecord(payload, "compositions", row, "uid")
    }
    suspend fun highlight(paper: String, start: Int, end: Int, quote: String, color: String, note: String, target: String = "passage") =
        append("highlights", buildJsonObject {
            require(end > start && quote.length == end - start && quote.length <= 8000)
            put("id", UUID.randomUUID().toString()); put("paper_key", paper); put("target", target)
            put("start", start); put("end", end); put("text", quote); put("color", color); put("note", note.take(4000))
            put("deleted", false); put("updated_at", stamp())
        })
    suspend fun collect(word: Word, source: JsonObject? = null) = mutate { payload ->
        val snapshot = payload.obj("snapshot")
        val rows = snapshot.rows("vocabulary")
        val existing = rows.firstOrNull { Practice.wordKey(it.str("term")) == Practice.wordKey(word.term) }
        val base = existing ?: JsonObject(mapOf("stage" to JsonPrimitive(0), "due" to JsonPrimitive(0), "reviewed_at" to JsonPrimitive(0)))
        val next = buildJsonObject {
            base.forEach(::put)
            put("term", word.term); put("meaning", word.meaning.ifBlank { base.str("meaning") })
            if (word.us.isNotBlank()) put("usphone", word.us)
            if (word.uk.isNotBlank()) put("ukphone", word.uk)
            put("updated_at", stamp()); put("tags", JsonArray(base.items("tags")))
            if (source != null) put("contexts", JsonArray((listOf(source) + base.rows("contexts")).distinct().take(12)))
        }
        withSnapshot(payload, JsonObject(snapshot + ("vocabulary" to JsonArray(rows.filter { it !== existing } + next))))
    }
    suspend fun review(word: Word, known: Boolean, book: String, keystrokes: Int, errors: Int, dueReview: Boolean) = mutate { payload ->
        val snapshot = payload.obj("snapshot")
        val rows = snapshot.rows("vocabulary")
        val existing = rows.firstOrNull { Practice.wordKey(it.str("term")) == Practice.wordKey(word.term) }
        val now = System.currentTimeMillis() / 1000
        val schedule = Practice.schedule(existing?.num("stage")?.toInt() ?: 0, known, now)
        val card = buildJsonObject {
            existing?.forEach(::put)
            put("term", word.term); put("meaning", word.meaning)
            if (word.us.isNotBlank()) put("usphone", word.us)
            if (word.uk.isNotBlank()) put("ukphone", word.uk)
            put("stage", schedule.stage); put("due", schedule.due); put("reviewed_at", now); put("updated_at", stamp())
            put("tags", JsonArray(existing?.items("tags").orEmpty()))
        }
        val study = snapshot.obj("vocab_study")
        val day = LocalDate.now().toString()
        val daily = study.obj("daily_stats")
        val replicas = daily.obj(day)
        val ours = replicas.obj(device)
        val counter = buildJsonObject {
            ours.forEach(::put)
            val field = if (dueReview) "reviews" else "words"
            put(field, ours.num(field).toInt() + 1)
            put("keystrokes", ours.num("keystrokes").toInt() + keystrokes)
            put("errors", ours.num("errors").toInt() + errors.coerceAtMost(keystrokes))
        }
        val progress = study.obj("book_progress")
        val bookData = progress.obj(book)
        val learned = if (known) (bookData.items("learned") + JsonPrimitive(Practice.wordKey(word.term))).distinct() else bookData.items("learned")
        val changed = JsonObject(study + mapOf("daily_stats" to JsonObject(daily +
            (day to JsonObject(replicas + (device to counter)))), "book_progress" to JsonObject(progress +
            (book to JsonObject(bookData + ("learned" to JsonArray(learned)))))))
        withSnapshot(payload, JsonObject(snapshot + mapOf("vocabulary" to JsonArray(rows.filter { it !== existing } + card), "vocab_study" to changed)))
    }

    suspend fun setting(key: String, value: JsonElement) = mutate { payload ->
        val snapshot = payload.obj("snapshot"); val study = snapshot.obj("vocab_study")
        val previous = study.obj("settings").obj(key)
        val settings = JsonObject(study.obj("settings") + (key to buildJsonObject {
            put("value", value); put("at", maxOf(System.currentTimeMillis(), previous.num("at").toLong() + 1))
        }))
        withSnapshot(payload, JsonObject(snapshot + ("vocab_study" to JsonObject(study + ("settings" to settings)))))
    }
    private suspend fun append(field: String, row: JsonObject, replace: String? = null) = mutate { withRecord(it, field, row, replace) }
    private fun withRecord(payload: JsonObject, field: String, row: JsonObject, replace: String?): JsonObject {
        val records = payload.obj("web_records")
        val rows = records.rows(field).filter { replace == null || it[replace] != row[replace] }
        return JsonObject(payload + ("web_records" to JsonObject(records + (field to JsonArray(rows + row)))))
    }
    private fun withSnapshot(payload: JsonObject, snapshot: JsonObject) = JsonObject(payload + ("snapshot" to snapshot))
    private fun stamp() = System.currentTimeMillis() / 1000.0
}
