package io.github.dkvkvk.verbafolio

import io.github.dkvkvk.verbafolio.data.*
import io.github.dkvkvk.verbafolio.domain.*
import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test
import java.util.Base64

class CoreTest {
    @Test fun webCryptoVectorWithUnicodeRoundTripsByteForByte() {
        val fixture = Crypto.parse(javaClass.getResourceAsStream("/sync-vector.json")!!.use { it.readBytes() })
        val payload = fixture.obj("payload")
        val envelope = fixture.obj("envelope")
        assertEquals(payload, Crypto.decrypt(envelope, fixture.str("passphrase")))
        assertEquals(envelope, Crypto.encrypt(payload, fixture.str("passphrase"), salt = Base64.getDecoder().decode(envelope.str("salt")),
            iv = Base64.getDecoder().decode(envelope.str("iv"))))
        assertThrows(IllegalArgumentException::class.java) { Crypto.decrypt(envelope, "incorrect") }
        val tampered = JsonObject(envelope + ("iterations" to JsonPrimitive(1)))
        assertThrows(IllegalArgumentException::class.java) { Crypto.decrypt(tampered, fixture.str("passphrase")) }
        assertNotEquals(Crypto.encrypt(payload, "test"), Crypto.encrypt(payload, "test"))
    }

    @Test fun spacedReviewMatchesDesktopStagesAndDueTimes() {
        val start = 1_700_000_000L
        assertEquals(Practice.Review(1, start + 86400), Practice.schedule(0, true, start))
        assertEquals(Practice.Review(3, start + 7 * 86400), Practice.schedule(2, true, start))
        assertEquals(Practice.Review(4, start + 30 * 86400), Practice.schedule(4, true, start))
        assertEquals(Practice.Review(0, start + 600), Practice.schedule(4, false, start))
    }

    @Test fun structuredQuestionsGradeOnlyObjectiveAnswersAndSplitPassages() {
        val a = Question("a", 21, "reading1", "text_1", "mcq", "Alpha", "A", "", listOf(Option("A", "yes")))
        val b = a.copy(uid = "b", number = 26, group = "text_2", answer = "B")
        val c = a.copy(uid = "c", number = 99, section = "writing", type = "essay", options = emptyList())
        val parts = Practice.parts("kaoyan", listOf(c, b, a), mapOf("reading1-text_2" to listOf(Passage("Second", 200))))
        assertEquals(listOf("reading1-text_1", "reading1-text_2", "writing"), parts.map(Part::id))
        assertEquals("Second", parts[1].passages.single().text)
        val grade = Practice.grade(listOf(a, b, c), mapOf("a" to "A", "b" to "C"))
        assertEquals(Practice.Grade(1, 2), grade)
        assertEquals(50, grade.percentage)
    }

    @Test fun lwwUsesTimestampTiesTombstonesAndReplicaMaxima() {
        fun payload(json: String) = Json.parseToJsonElement(json).jsonObject
        val a = payload("""{"format":"verba-folio-sync-1",
            "snapshot":{"format":"cet-lan-snapshot-1","vocabulary":[{"term":"Folio","meaning":"older","updated_at":1,"tags":["x"]}],
            "vocab_study":{"daily_stats":{"2026-12-11":{"a":{"words":3},"b":{"words":2}}}}},
            "web_records":{"notes":[{"uid":"p","note":"new","updated_at":10}],
            "mastery":[{"uid":"q","resolved":false,"updated_at":8}],
            "highlights":[{"id":"h","paper_key":"p","text":"x","deleted":false,"updated_at":5}],
            "compositions":[{"uid":"t","paper_key":"p","draft":"old","updated_at":4,"completed_at":7}]}}""")
        val b = payload("""{"format":"verba-folio-sync-1",
            "snapshot":{"format":"cet-lan-snapshot-1","vocabulary":[{"term":"folio","meaning":"newer","updated_at":2,"tags":[]}],
            "vocab_study":{"daily_stats":{"2026-12-11":{"a":{"words":2},"c":{"words":4}}}}},
            "web_records":{"notes":[{"uid":"p","note":"old","updated_at":4}],
            "mastery":[{"uid":"q","resolved":true,"updated_at":8}],
            "highlights":[{"id":"h","paper_key":"p","text":"x","deleted":true,"updated_at":5}],
            "compositions":[{"uid":"t","paper_key":"p","draft":"revised","updated_at":6}]}}""")
        val merged = SyncMerge.merge(a, b)
        val snapshot = merged.obj("snapshot")
        assertEquals("newer", snapshot.rows("vocabulary").single().str("meaning"))
        assertTrue(snapshot.rows("vocabulary").single().items("tags").isEmpty())
        val totals = snapshot.obj("vocab_study").obj("daily_stats").obj("2026-12-11")
        assertEquals(9, totals.values.filterIsInstance<JsonObject>().sumOf { it.num("words").toInt() })
        val records = merged.obj("web_records")
        assertEquals("new", records.rows("notes").single().str("note"))
        assertEquals("true", records.rows("mastery").single().str("resolved"))
        assertEquals("true", records.rows("highlights").single().str("deleted"))
        assertEquals("revised", records.rows("compositions").single().str("draft"))
        assertEquals(7.0, records.rows("compositions").single().num("completed_at"), 0.0)
        assertEquals(merged, SyncMerge.merge(merged, merged))
    }

    @Test fun manifestAndCandidateOrderingAndHttpsValidation() {
        val manifest = Json.decodeFromString<TrackManifest>(
            javaClass.getResourceAsStream("/audio-vector.json")!!.bufferedReader().use { it.readText() })
        val track = manifest.find("cet4\\2025-12\\第1套\\听力\\听力音频.m4a")!!
        val urls = Sources.audio(track, manifest.defaultBase, "https://preferred.example/archive/")
        assertEquals("https://preferred.example/archive/" + track.filename, urls[0])
        assertEquals("https://static.example/" + track.filename, urls[1])
        assertEquals(Sources.PAGES + "content/audio/" + track.filename, urls[2])
        assertEquals(Sources.mirrors.first() + track.url, urls[3])
        assertEquals(track.url, urls.last())
        listOf("javascript:x", "http://example.com/", "https://user:secret@example.com/", "https://example.com/#key").forEach {
            assertThrows(IllegalArgumentException::class.java) { Sources.https(it) }
        }
        assertThrows(IllegalArgumentException::class.java) { Sources.audio(track.copy(filename = "../audio.m4a")) }
        assertThrows(IllegalArgumentException::class.java) { Sources.audio(track.copy(url = "https://github.com.example/" + track.filename)) }
    }
}
