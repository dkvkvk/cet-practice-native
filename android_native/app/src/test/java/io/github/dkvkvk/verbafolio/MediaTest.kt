package io.github.dkvkvk.verbafolio

import androidx.media3.common.C
import androidx.media3.common.DataReader
import androidx.media3.extractor.*
import androidx.media3.extractor.mp4.Mp4Extractor
import io.github.dkvkvk.verbafolio.data.Assets
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import java.io.File
import java.io.RandomAccessFile
import kotlin.math.abs

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
@androidx.annotation.OptIn(androidx.media3.common.util.UnstableApi::class)
class MediaTest {
    @Test fun publishedM4aHasAudioDurationAndSeekableSamples() {
        val audio = File("../.tooling/cet4-2025-12-set1.m4a")
        assumeTrue(audio.isFile)
        val assets = Assets(RuntimeEnvironment.getApplication())
        val track = assets.manifest.tracks.values.single { it.filename == audio.name }
        val extractor = Mp4Extractor(androidx.media3.extractor.text.DefaultSubtitleParserFactory())
        var hasAudio = false
        var mapping: SeekMap? = null
        extractor.init(object : ExtractorOutput {
            override fun track(id: Int, type: Int): TrackOutput {
                if (type == C.TRACK_TYPE_AUDIO) hasAudio = true
                return DiscardingTrackOutput()
            }
            override fun endTracks() = Unit
            override fun seekMap(map: SeekMap) { mapping = map }
        })
        try {
            RandomAccessFile(audio, "r").use { stream ->
                val reader = DataReader { bytes, from, len -> stream.read(bytes, from, len) }
                fun offset(position: Long): ExtractorInput {
                    stream.seek(position)
                    return DefaultExtractorInput(reader, position, stream.length())
                }
                var input = offset(0)
                assertTrue(extractor.sniff(input))
                input.resetPeekPosition()
                val holder = PositionHolder()
                var count = 0
                while (mapping == null && count++ < 500) {
                    when (extractor.read(input, holder)) {
                        Extractor.RESULT_SEEK -> input = offset(holder.position)
                        Extractor.RESULT_END_OF_INPUT -> break
                    }
                }
                val map = checkNotNull(mapping)
                assertTrue(hasAudio && map.isSeekable)
                assertEquals(track.duration, map.durationUs / 1_000_000.0, 0.5)
                for (seconds in listOf(42L, 786L, 1200L, 73L)) {
                    val target = seconds * 1_000_000
                    val point = map.getSeekPoints(target).first
                    assertTrue(abs(point.timeUs - target) < 100_000)
                    assertTrue(point.position in 0 until audio.length())
                    extractor.seek(point.position, point.timeUs)
                    input = offset(point.position)
                    assertEquals(Extractor.RESULT_CONTINUE, extractor.read(input, holder))
                }
            }
        } finally { extractor.release() }
    }
}
