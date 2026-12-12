package io.github.dkvkvk.verbafolio

import android.content.Context
import androidx.work.testing.TestListenableWorkerBuilder
import androidx.work.ListenableWorker
import androidx.work.workDataOf
import kotlinx.coroutines.runBlocking
import io.github.dkvkvk.verbafolio.data.*
import io.github.dkvkvk.verbafolio.domain.*
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import java.io.File
import java.io.ByteArrayOutputStream
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class OfflineTest {
    private val context: Context get() = RuntimeEnvironment.getApplication()
    private val tooling = File("../.tooling")

    @Test fun catalogIsCompleteWithoutNetworkOrInstalledDatabase() {
        val assets = Assets(context)
        val repo = PaperRepository(context, assets)
        assertEquals(168, repo.catalog.size)
        assertEquals(8341, repo.catalog.sumOf { it.count })
        assertEquals(95, repo.catalog.count { assets.manifest.find(it.audio) != null })
        assertEquals(76, assets.manifest.tracks.size)
        assertEquals(12, assets.books.size)
        assertEquals(57350, assets.books.sumOf { it.length })
        assertTrue(repo.cachedKeys().isEmpty())
    }

    @Test fun rejectTraversalAndDuplicatePaths() {
        for (path in listOf("../escape", "kaoyan-assets/../bad.png", "CET-Practice/_internal/seed/cet6.db")) {
            val bytes = ByteArrayOutputStream()
            ZipOutputStream(bytes).use { zip ->
                for (name in listOf("seed/cet6.db", path)) {
                    zip.putNextEntry(ZipEntry(name))
                    zip.write(1)
                    zip.closeEntry()
                }
            }
            val target = File(context.cacheDir, "stage").apply { mkdirs() }
            assertThrows(Exception::class.java) { BankArchive.unpack(bytes.toByteArray().inputStream(), target) }
            assertFalse(File(context.cacheDir, "escape").exists())
            target.deleteRecursively()
        }
    }

    @Test fun resumeFailoverAndRejectCorruption() {
        MockWebServer().use { server ->
            server.start()
            val http = okhttp3.OkHttpClient.Builder().addInterceptor { chain ->
                chain.proceed(chain.request().newBuilder().url(server.url("/data")).build())
            }.build()
            val assets = Assets(context, http)
            val output = File(context.cacheDir, "test.bin")
            val temp = File(output.path + ".part")
            temp.writeText("abcd")
            val expected = Assets.sha256(temp)
            temp.writeText("ab")
            val urls = listOf("https://one.example/file", "https://two.example/file")
            server.enqueue(MockResponse().setResponseCode(503))
            server.enqueue(MockResponse().setResponseCode(206).addHeader("Content-Range", "bytes 2-3/4").setBody("cd"))
            assertEquals("abcd", assets.download(output, urls, 4, expected) {}.readText())
            assertEquals("bytes=2-", server.takeRequest().getHeader("Range"))
            assertEquals("bytes=2-", server.takeRequest().getHeader("Range"))
            output.delete()
            server.enqueue(MockResponse().setBody("oops"))
            server.enqueue(MockResponse().setHeader("Content-Type","text/html").setBody("abcd"))
            assertThrows(IllegalStateException::class.java) { assets.download(output, urls, 4, expected) {} }
            assertFalse(output.exists())
            temp.writeText("xx")
            server.enqueue(MockResponse().setBody("abcd"))
            assertEquals("abcd", assets.download(output, urls, 4, expected) {}.readText())
        }
    }

    @Test fun pausedDownloadCanResumeWithExactRangeAndWithoutLosingBytes() {
        MockWebServer().use { server ->
            server.start()
            val http = okhttp3.OkHttpClient.Builder().addInterceptor { chain ->
                chain.proceed(chain.request().newBuilder().url(server.url("/sample")).build())
            }.build()
            val assets = Assets(context, http)
            val output = File(context.cacheDir, "resume.bin")
            val bytes = ByteArray(200000) { (it % 97).toByte() }
            val original = File(context.cacheDir, "original.bin").also { it.writeBytes(bytes) }
            val hash = Assets.sha256(original)
            val urls = listOf("https://example.org/audio")
            server.enqueue(MockResponse().setBody(okio.Buffer().write(bytes)))
            assertThrows(java.util.concurrent.CancellationException::class.java) {
                assets.download(output, urls, bytes.size.toLong(), hash) { throw java.util.concurrent.CancellationException() }
            }
            assertFalse(output.exists())
            val offset = File(output.path + ".part").length().toInt()
            assertTrue(offset in 1 until bytes.size)
            server.takeRequest()
            server.enqueue(MockResponse().setResponseCode(206)
                .addHeader("Content-Range", "bytes $offset-199999/200001").setBody("bad range"))
            server.enqueue(MockResponse().setResponseCode(206)
                .addHeader("Content-Range", "bytes $offset-199999/200000")
                .setBody(okio.Buffer().write(bytes, offset, bytes.size - offset)))
            assets.download(output, urls + "https://second.example.org/audio", bytes.size.toLong(), hash) {}
            assertEquals("bytes=$offset-", server.takeRequest().getHeader("Range"))
            assertEquals("bytes=$offset-", server.takeRequest().getHeader("Range"))
            assertArrayEquals(bytes, output.readBytes())
            assertFalse(File(output.path + ".part").exists())
        }
    }

    @Test fun realArchiveAndSinglePapersAgree() {
        val zip = File(tooling, Assets.BANK_NAME)
        assumeTrue("Supply the official fixture under android_native/.tooling", zip.isFile)
        assertEquals(Assets.BANK_HASH, Assets.sha256(zip))
        val assets = Assets(context)
        val repo = PaperRepository(context, assets)
        val bank = repo.bank
        zip.copyTo(assets.bankFile, overwrite = true)
        assertEquals(0L, Resource(BANK, "全部真题与题图", Assets.BANK_SIZE, partial = assets.bankPartial()).remaining)
        val worker = TestListenableWorkerBuilder<AssetWorker>(context)
            .setInputData(workDataOf("asset" to BANK, "title" to "全部真题与题图")).build()
        val result = runBlocking { worker.doWork() }
        assertEquals(ListenableWorker.Result.success(), result)
        assertFalse(assets.bankFile.exists())
        assertTrue(bank.ready)
        assertEquals(168, repo.cachedKeys().size)
        val papers = File(tooling, "fixtures/content/papers")
        val images = mutableSetOf<String>()
        var total = 0
        for (header in repo.catalog) {
            val offline = repo.open(header.key)
            val remote = PaperJson.parse(header, File(papers, header.key + ".json").readText())
            val key = header.key
            assertEquals(key, remote.header.audio, offline.header.audio)
            assertEquals(key, remote.parts.map { it.id }, offline.parts.map { it.id })
            assertEquals(key, remote.transcript, offline.transcript)
            for ((part, other) in remote.parts.zip(offline.parts)) {
                assertEquals(key + part.id, part.passages, other.passages)
                assertEquals(key, part.items.map { it.uid }, other.items.map { it.uid })
                for ((a,b) in part.items.zip(other.items)) {
                    assertEquals(a.uid, a.options, b.options)
                    assertEquals(a.uid, a.answer, b.answer)
                    assertEquals(a.uid, a.images, b.images)
                    assertEquals(a.uid, a.explanation, b.explanation)
                    images.addAll(a.images)
                    total++
                }
                part.passages.forEach { images.addAll(it.images) }
            }
        }
        assertEquals(8341, total)
        assertEquals(46, images.size)
        assertTrue(images.all { bank.image(it)?.isFile == true })
        bank.clear()
        assertFalse(bank.ready)
    }

    @Test fun realTrackVerifiesBeforePlayingAndCorruptionIsRemoved() {
        val audio = File(tooling, "cet4-2025-12-set1.m4a")
        assumeTrue(audio.isFile)
        val assets = Assets(context)
        val track = assets.manifest.tracks.values.single { it.filename == audio.name }
        val file = audio.copyTo(assets.audioFile(track), overwrite = true)
        assertEquals(file, assets.verifiedAudio(track))
        val groups = Listening.cues(assets.asset("cet4ListeningCues.json"), "cet4-2025-12-1", track.duration)
        assertEquals(8, groups.size)
        java.io.RandomAccessFile(file, "rw").use { data ->
            val previous = data.read()
            data.seek(0)
            data.write(previous xor 1)
        }
        assertNull(assets.verifiedAudio(track))
        assertFalse(file.exists())
    }

    @org.robolectric.annotation.GraphicsMode(org.robolectric.annotation.GraphicsMode.Mode.NATIVE)
    @Test fun paperAndQuestionImageRemainUsableAfterNetworkStops() {
        val base = File(tooling, "fixtures/content")
        val id = "1998-kaoyan-historical"
        val article = File(base, "papers/$id.json")
        assumeTrue(article.isFile)
        val server = MockWebServer()
        server.start()
        val image = "d53f27f88fc028ce0fb938207b8596cd92cc931d260940b5fdc222e67529bf50.jpg"
        val expected = File(base, "images/$image")
        var offline = false
        val http = okhttp3.OkHttpClient.Builder().addInterceptor { chain ->
            check(!offline) { "Unexpected network access in offline mode" }
            val path = chain.request().url.encodedPath
            chain.proceed(chain.request().newBuilder().url(server.url(path)).build())
        }.build()
        val repo = PaperRepository(context, Assets(context, http))
        try {
            repo.clearSingles()
            server.enqueue(MockResponse().setBody(article.readText()))
            server.enqueue(MockResponse().setBody("Unavailable"))
            server.enqueue(MockResponse().setBody(okio.Buffer().write(expected.readBytes())))
            val paper = repo.open(id)
            assertThrows(IllegalArgumentException::class.java) { repo.cacheFigures(paper) }
            assertFalse(id in repo.cachedKeys())
            repo.cacheFigures(paper)
            assertEquals(3, server.requestCount)
            assertTrue(server.takeRequest().path!!.endsWith("/papers/$id.json"))
            assertTrue(server.takeRequest().path!!.endsWith("/images/$image"))
            offline = true
            val fresh = PaperRepository(context, Assets(context, http))
            assertTrue(id in fresh.cachedKeys())
            val reopened = fresh.open(id)
            assertEquals(paper, reopened)
            fresh.cacheFigures(reopened)
            assertArrayEquals(expected.readBytes(), fresh.figure(image)!!.readBytes())
        } finally { repo.clearSingles(); server.shutdown() }
    }

    @Test fun realDictionariesOpenFromDisk() {
        val folder = File(tooling, "fixtures/content/dicts")
        assumeTrue(folder.exists())
        val assets = Assets(context)
        assets.books.forEach { book ->
            File(folder, book.id + ".json").copyTo(assets.dictionaryFile(book), true)
            assertEquals(book.length, assets.dictionary(book).size)
        }
    }
}
