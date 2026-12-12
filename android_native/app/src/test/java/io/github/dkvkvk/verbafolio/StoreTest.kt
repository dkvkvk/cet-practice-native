package io.github.dkvkvk.verbafolio

import android.content.Context
import io.github.dkvkvk.verbafolio.data.LearningStore
import io.github.dkvkvk.verbafolio.domain.*
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class StoreTest {
    private val context: Context get() = RuntimeEnvironment.getApplication()
    private val db = lazy { LearningStore(context) }
    private val store get() = db.value
    @org.junit.After fun close() { if (db.isInitialized()) store.close() }

    @Test fun studioArchiveAndOfflineChecks() = runBlocking {
        val crypto = io.github.dkvkvk.verbafolio.data.Crypto
        val vector = crypto.parse(javaClass.getResourceAsStream("/writing-vector.json")!!.use { it.readBytes() })
        val pass = vector.str("passphrase")
        val incoming = crypto.decrypt(vector.obj("envelope"), pass)
        assertEquals(vector.obj("payload"), incoming)
        val row = incoming.obj("web_records").rows("compositions").single()
        store.studio(JsonObject(row + ("updated_at" to JsonPrimitive(1))))
        store.merge(incoming)
        val exported = store.wire(store.snapshot())
        val back = crypto.decrypt(crypto.encrypt(exported, pass), pass)
        assertEquals(row, back.obj("web_records").rows("compositions").single())
        val guide = Json.parseToJsonElement(context.assets.open("writing-guide.json").bufferedReader().use { it.readText() }).jsonObject
        val result = Writing.check("good good good,word. End.", row, guide)
        assertEquals(5, result.count)
        assertEquals(150..200, result.target)
        assertEquals(4, result.notes.size)
        assertEquals("We −read +write", Writing.diff("We read", "We write"))
    }

    @Test @Config(sdk = [26, 34, 35])
    fun upgradeFromV36PreservesExistingSnapshotAndSupportsDrafts() = runBlocking {
        val original = Json.parseToJsonElement("""{"format":"verba-folio-sync-1","snapshot":{"vocabulary":[{"term":"reading","meaning":"阅读"}]},"web_records":{"attempts":[]}}""").jsonObject
        context.openOrCreateDatabase("folio-learning.db", Context.MODE_PRIVATE, null).use {
            it.execSQL("CREATE TABLE learning_snapshot (id INTEGER NOT NULL PRIMARY KEY, payload TEXT NOT NULL)")
            it.execSQL("INSERT INTO learning_snapshot VALUES(1,?)", arrayOf(original.toString()))
            it.version = 1
        }
        assertEquals(original, store.snapshot())
        val answer = mapOf("cet4-2025-12-1:cloze:26" to "C")
        store.saveExercise("sample", answer, emptySet())
        assertEquals(answer, store.exercise("sample")?.choices())
        assertEquals(original, store.snapshot())
    }

    @Test fun gradingDoesNotDuplicateAndDrillsDoNotOverwriteThePaper() = runBlocking {
        val key = "cet4-2025-12-1"
        val q = Question("$key:cloze:26", 26, "cloze", "", "blank", "26", "B", "解析",
            listOf(Option("A","have"), Option("B","has")))
        val paper = Paper(PaperHeader(0, key, "cet4", "样卷", null), listOf(Part("cloze", "cloze", "选词填空", listOf(q))), "")
        val choices = mapOf(q.uid to "A")
        store.saveExercise(key, choices, emptySet())
        assertTrue(Review.mistakes(store.snapshot()).isEmpty())
        repeat(2) { store.submit(paper, setOf("cloze"), choices) }
        val row = Review.mistakes(store.snapshot()).single()
        assertFalse(row.mastered)
        assertEquals(1, row.errors)
        store.redo(key, q, "B")
        assertTrue(Review.mistakes(store.snapshot()).single().mastered)
        assertEquals(choices, store.exercise(key)?.choices())
        store.redo(key, q, "A")
        assertFalse(Review.mistakes(store.snapshot()).single().mastered)
        store.bookmark(key, q, true)
        assertEquals(q.uid, Review.favorites(store.snapshot()).single().uid)
        store.bookmark(key, q, false)
        assertTrue(Review.favorites(store.snapshot()).isEmpty())
        store.highlight(key, 2, 5, "abc", "yellow", "笔记")
        val highlight = Review.highlights(store.snapshot()).single()
        store.editMark(highlight.record, "批注", "green", true)
        assertTrue(Review.highlights(store.snapshot()).isEmpty())
    }

    @Test fun spellingProgressAndWordMistakesRoundTrip() = runBlocking {
        val word = Word("science", "科学")
        val book = "CET4_T"
        val source = buildJsonObject {
            put("paper_key", "cet4-2025-12-1")
            put("uid", "cet4-2025-12-1:reading1:47")
            put("sentence", "I like science.")
        }
        store.collect(word, source)
        store.chapter(book, 3)
        store.review(word, false, book, 6, Listening.spelling(word.term, "sience"), false)
        val archive = store.snapshot()
        val snapshot = archive.obj("snapshot")
        assertEquals(setOf("science"), Vocabulary.mistakes(snapshot))
        val progress = snapshot.obj("vocab_study").obj("book_progress").obj(book)
        assertEquals(3, progress.num("chapter").toInt())
        val counter = progress.obj("wrong").obj("science").values.single().jsonObject
        assertEquals(1, counter.obj("letters").num("c> ").toInt())
        val due = snapshot.rows("vocabulary").single().num("due").toLong()
        assertTrue(Vocabulary.queue(snapshot, due - 1).isEmpty())
        assertEquals(word, Vocabulary.queue(snapshot, due).single())
        store.updateWord(word.term, word.meaning, listOf("学科","学科","真题"))
        store.review(word, true, Vocabulary.PERSONAL, 0, null, true, drill = true)
        store.merge(archive)
        val restored = store.snapshot().obj("snapshot")
        assertTrue(Vocabulary.mistakes(restored).isEmpty())
        val card = restored.rows("vocabulary").single()
        assertEquals(2, card.items("tags").size)
        assertEquals(source, card.rows("contexts").single())
        store.review(word, false, Vocabulary.PERSONAL, 0, null, true)
        assertTrue(word.term in Vocabulary.mistakes(store.snapshot().obj("snapshot")))
    }
}
