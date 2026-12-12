package io.github.dkvkvk.verbafolio.data

import android.content.Context
import androidx.room.*
import androidx.room.migration.Migration
import androidx.sqlite.db.SupportSQLiteDatabase
import io.github.dkvkvk.verbafolio.BuildConfig
import io.github.dkvkvk.verbafolio.domain.*
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.Dispatchers
import kotlinx.serialization.json.*
import java.time.LocalDate
import java.util.UUID

@Entity(tableName = "learning_snapshot")
data class SnapshotRow(@PrimaryKey val id: Int = 1, val payload: String)

@Entity(tableName = "exercise")
data class ExerciseRow(@PrimaryKey val paper: String, val answers: String, val submitted: String) {
    fun choices() = Json.decodeFromString<Map<String, String>>(answers)
    fun graded() = Json.decodeFromString<Set<String>>(submitted)
}

@Dao
interface SnapshotDao {
    @Query("SELECT * FROM learning_snapshot WHERE id=1") fun observe(): Flow<SnapshotRow?>
    @Query("SELECT * FROM learning_snapshot WHERE id=1") suspend fun read(): SnapshotRow?
    @Insert(onConflict = OnConflictStrategy.REPLACE) suspend fun write(row: SnapshotRow)
    @Query("SELECT * FROM exercise") fun exercises(): Flow<List<ExerciseRow>>
    @Query("SELECT * FROM exercise WHERE paper=:paper") suspend fun exercise(paper: String): ExerciseRow?
    @Insert(onConflict = OnConflictStrategy.REPLACE) suspend fun save(row: ExerciseRow)
}

@Database(entities = [SnapshotRow::class, ExerciseRow::class], version = 2, exportSchema = false)
abstract class LearningDatabase : RoomDatabase() { abstract fun snapshots(): SnapshotDao }

class LearningStore(context: Context) : java.io.Closeable {
    private val database = Room.databaseBuilder(context, LearningDatabase::class.java, "folio-learning.db")
        .setJournalMode(RoomDatabase.JournalMode.TRUNCATE)
        .addCallback(object : RoomDatabase.Callback() {
            override fun onOpen(db: SupportSQLiteDatabase) {
                db.query("PRAGMA busy_timeout = 5000").close()
            }
        })
        .addMigrations(object : Migration(1, 2) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL("CREATE TABLE IF NOT EXISTS exercise (paper TEXT NOT NULL PRIMARY KEY, answers TEXT NOT NULL, submitted TEXT NOT NULL)")
            }
        }).build()
    override fun close() = database.close()
    private val dao = database.snapshots()
    val prefs = context.getSharedPreferences("folio", Context.MODE_PRIVATE)
    private val device = prefs.getString("replica", null) ?: ("a-" + UUID.randomUUID().toString().replace("-", "").take(22))
        .also { prefs.edit().putString("replica", it).apply() }
    val exercises = dao.exercises()
    val data = dao.observe().map(::decode).flowOn(Dispatchers.Default)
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
        "version" to JsonPrimitive(BuildConfig.VERSION_NAME), "user" to JsonPrimitive(""), "updated_at" to JsonPrimitive(System.currentTimeMillis() / 1000)))

    suspend fun exercise(key: String) = dao.exercise(key)
    suspend fun saveExercise(key: String, choices: Map<String, String>, graded: Set<String>) =
        dao.save(ExerciseRow(key, Json.encodeToString(choices), Json.encodeToString(graded)))

    suspend fun submit(paper: Paper, ids: Set<String>, choices: Map<String, String>) = database.withTransaction {
        val prior = dao.exercise(paper.header.key)?.graded().orEmpty()
        val newlyGraded = ids - prior
        if (newlyGraded.isEmpty()) return@withTransaction
        val questions = paper.parts.filter { it.id in newlyGraded }.flatMap(Part::items)
        val time = stamp()
        val attempts = questions.filter { it.options.isNotEmpty() && !it.answer.isNullOrEmpty() }.map { question ->
            val choice = choices[question.uid].orEmpty()
            buildJsonObject {
                put("uid", question.uid); put("paper_key", paper.header.key); put("q_no", question.number); put("stem", question.stem.take(200))
                put("chosen", choice); put("answer", question.answer)
                put("is_correct", if (choice == question.answer) 1 else 0)
                put("submitted_at", time); put("round_finished", true)
            }
        }
        val mistakes = attempts.filter { it.str("chosen").isNotEmpty() && it.str("chosen") != it.str("answer") }
            .map { it.str("uid") }.toSet()
        mutate { payload ->
            val records = payload.obj("web_records")
            val mastery = records.rows("mastery").filterNot { it.str("uid") in mistakes } +
                mistakes.map { uid -> buildJsonObject { put("uid", uid); put("resolved", false); put("updated_at", time) } }
            val next = JsonObject(records + mapOf(
                "attempts" to JsonArray(records.rows("attempts") + attempts), "mastery" to JsonArray(mastery)))
            JsonObject(payload + ("web_records" to next))
        }
        saveExercise(paper.header.key, choices, prior + newlyGraded)
    }

    suspend fun redo(paper: String, question: Question, choice: String) = database.withTransaction {
        append("attempts", buildJsonObject {
            put("uid", question.uid); put("paper_key", paper); put("q_no", question.number); put("stem", question.stem.take(200))
            put("chosen", choice); put("answer", question.answer)
            put("is_correct", if (choice == question.answer) 1 else 0)
            put("submitted_at", stamp()); put("round_finished", true)
        })
        mastery(question.uid, choice == question.answer)
    }

    suspend fun bookmark(key: String, question: Question, active: Boolean) = mutate { payload ->
        val records = payload.obj("web_records")
        val kept = records.rows("bookmarks").filterNot { it.str("uid") == question.uid }
        val rows = if (!active) kept else kept + buildJsonObject {
            put("uid", question.uid); put("paper_key", key); put("q_no", question.number); put("stem", question.stem.take(200))
            put("section", question.section); put("updated_at", stamp())
        }
        JsonObject(payload + ("web_records" to JsonObject(records + ("bookmarks" to JsonArray(rows)))))
    }

    suspend fun editMark(row: JsonObject, note: String, color: String, deleted: Boolean) =
        append("highlights", JsonObject(row + mapOf("note" to JsonPrimitive(note.take(4000)), "color" to JsonPrimitive(color),
            "deleted" to JsonPrimitive(deleted), "updated_at" to JsonPrimitive(stamp()))), "id")

    suspend fun mastery(uid: String, resolved: Boolean) = append("mastery", buildJsonObject {
        put("uid", uid); put("resolved", resolved); put("updated_at", stamp())
    }, "uid")
    suspend fun studio(row: JsonObject) = mutate { payload ->
        withRecord(payload, "compositions", row, "uid")
    }
    suspend fun draft(paper: String, question: Question, text: String, rubric: Set<Int>, completed: Boolean) = mutate { payload ->
        val previous = payload.obj("web_records").rows("compositions").firstOrNull { it.str("uid") == question.uid && it.str("paper_key") == paper }
        val row = buildJsonObject {
            previous?.forEach { (key, value) -> put(key, value) }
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
    suspend fun review(word: Word, known: Boolean, book: String, keystrokes: Int, diff: Difference?, dueReview: Boolean,
                       drill: Boolean = false) = mutate { payload ->
        val snapshot = payload.obj("snapshot")
        val rows = snapshot.rows("vocabulary")
        val existing = rows.firstOrNull { Practice.wordKey(it.str("term")) == Practice.wordKey(word.term) }
        val now = System.currentTimeMillis() / 1000
        val schedule = Practice.schedule(existing?.num("stage")?.toInt() ?: 0, known, now)
        val card = buildJsonObject {
            existing?.forEach(::put)
            put("term", word.term); put("meaning", word.meaning.ifBlank { existing?.str("meaning").orEmpty() })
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
            put("errors", ours.num("errors").toInt() + (diff?.errors ?: 0).coerceAtMost(keystrokes))
            diff?.edits?.filterNot(Edit::matches)?.groupBy { it.expected.uppercase() }?.forEach { (letter, rows) ->
                if (letter.length == 1 && letter[0] in 'A'..'Z') {
                    val name = "missed_$letter"
                    put(name, ours.num(name).toInt() + rows.size)
                }
            }
        }
        val updated = JsonObject(study + ("daily_stats" to JsonObject(
            (daily + (day to JsonObject(replicas + (device to counter)))).toSortedMap().entries.toList().takeLast(366).associate { it.toPair() }
        )))
        val recorded = Vocabulary.record(updated, word.term, known, book, device, diff?.edits.orEmpty(), System.currentTimeMillis())
        val changed = if (drill && known) Vocabulary.mark(recorded, word.term, true, System.currentTimeMillis()) else recorded
        withSnapshot(payload, JsonObject(snapshot + mapOf("vocabulary" to JsonArray(rows.filter { it !== existing } + card), "vocab_study" to changed)))
    }

    suspend fun chapter(id: String, value: Int) = mutate { payload ->
        val snapshot = payload.obj("snapshot")
        val study = Vocabulary.chapter(snapshot.obj("vocab_study"), id, value, System.currentTimeMillis())
        withSnapshot(payload, JsonObject(snapshot + ("vocab_study" to study)))
    }

    suspend fun updateWord(term: String, meaning: String, tags: List<String>) = mutate { payload ->
        val snapshot = payload.obj("snapshot")
        val cards = snapshot.rows("vocabulary").map { row ->
            if (Practice.wordKey(row.str("term")) != Practice.wordKey(term)) row
            else JsonObject(row + mapOf("meaning" to JsonPrimitive(meaning.trim().take(3000)),
                "tags" to JsonArray(tags.map { it.trim().take(24) }.filter(String::isNotBlank).distinct().take(12).map(::JsonPrimitive)),
                "updated_at" to JsonPrimitive(stamp())))
        }
        withSnapshot(payload, JsonObject(snapshot + ("vocabulary" to JsonArray(cards))))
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
        val rows = records.rows(field).filter { replace == null || it[replace] != row[replace] ||
            (field == "compositions" && it["paper_key"] != row["paper_key"]) }
        return JsonObject(payload + ("web_records" to JsonObject(records + (field to JsonArray(rows + row)))))
    }
    private fun withSnapshot(payload: JsonObject, snapshot: JsonObject) = JsonObject(payload + ("snapshot" to snapshot))
    private fun stamp() = System.currentTimeMillis() / 1000.0
}
