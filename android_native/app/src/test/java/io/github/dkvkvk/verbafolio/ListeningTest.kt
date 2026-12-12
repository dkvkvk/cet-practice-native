package io.github.dkvkvk.verbafolio

import io.github.dkvkvk.verbafolio.domain.Listening
import org.junit.Assert.*
import org.junit.Test

class ListeningTest {
    @Test fun questionGroupsRequireMatchingTrackAndSafeBounds() {
        val json = """{"paper":{"duration":65.33,"cues":[{"from":1,"to":2,"start":12.45},{"from":3,"to":5,"start":37.2}]}}"""
        val groups = Listening.cues(json, "paper", 65.5)
        assertEquals(listOf(12450L, 37200L), groups.map { it.millis })
        assertEquals("1–2", groups.first().label)
        assertTrue(Listening.cues(json, "paper", 70.0).isEmpty())
        assertTrue(Listening.cues(json, "missing", 65.33).isEmpty())
        assertTrue(Listening.cues(json.replace("37.2", "88.0"), "paper", 65.33).isEmpty())
        assertTrue(Listening.cues(json.replace("37.2", "1.0"), "paper", 65.33).isEmpty())
    }

    @Test fun dictationIgnoresCaseAndPunctuationAndFindsOmittedWords() {
        val text = "Mr. King left the house. Did he stop?\nYes!"
        assertEquals(listOf("Mr. King left the house.", "Did he stop?", "Yes!"), Listening.lines(text))
        val missed = Listening.dictation("She’s got some good news.", "SHE'S got good news!")
        assertEquals(1, missed.errors)
        assertEquals(80, missed.percent)
        assertEquals(listOf("some"), missed.missed)
        assertEquals(100, Listening.dictation("That's right.", "that’s RIGHT!").percent)
    }

    @Test fun spellingHighlightsEditsWithoutShiftingRemainingLetters() {
        val skipped = Listening.spelling("science", "sience")
        assertEquals(1, skipped.errors)
        assertEquals(listOf("c"), skipped.missed)
        val extra = Listening.spelling("wonder", "wonderful")
        assertEquals(3, extra.errors)
        assertEquals(0, Listening.spelling("Word", " word ").errors)
    }
}
