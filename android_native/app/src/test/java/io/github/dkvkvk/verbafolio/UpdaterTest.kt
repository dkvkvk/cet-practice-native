package io.github.dkvkvk.verbafolio

import io.github.dkvkvk.verbafolio.data.AppUpdate
import io.github.dkvkvk.verbafolio.data.AppUpdater
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonArray
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okio.Buffer
import org.junit.Assert.*
import org.junit.Test
import java.nio.file.Files
import java.security.MessageDigest

class UpdaterTest {
    @Test fun selectsNewestTrustedAndroidReleaseAndIgnoresInvalidOnes() {
        val raw = """
        [
          {
            "tag_name": "v9.0.0",
            "draft": true,
            "prerelease": false,
            "html_url": "https://github.com/dkvkvk/verba-folio/releases/tag/v9.0.0",
            "assets": [{ "name": "VerbaFolio-9.0.0-android-arm64.apk", "size": 100, "browser_download_url": "https://github.com/dkvkvk/verba-folio/releases/download/v9.0.0/VerbaFolio-9.0.0-android-arm64.apk" }]
          },
          {
            "tag_name": "android-v3.9.0",
            "draft": false,
            "prerelease": false,
            "html_url": "https://evil.example/releases/tag/android-v3.9.0",
            "assets": [{ "name": "VerbaFolio-3.9.0-android-arm64.apk", "size": 100, "browser_download_url": "https://evil.example/VerbaFolio-3.9.0-android-arm64.apk" }]
          },
          {
            "tag_name": "v3.8.0",
            "draft": false,
            "prerelease": false,
            "html_url": "https://github.com/dkvkvk/verba-folio/releases/tag/v3.8.0",
            "body": "### v3.8.0\n- Windows only release",
            "assets": [{ "name": "CET-Practice-Setup-3.8.0-win-x64.exe", "size": 1000, "browser_download_url": "https://github.com/dkvkvk/verba-folio/releases/download/v3.8.0/CET-Practice-Setup-3.8.0-win-x64.exe" }]
          },
          {
            "tag_name": "android-v3.7.2",
            "draft": false,
            "prerelease": false,
            "html_url": "https://github.com/dkvkvk/verba-folio/releases/tag/android-v3.7.2",
            "body": "### Android v3.7.2\n- In-app updater",
            "assets": [
              { "name": "VerbaFolio-3.7.2-android-arm64.apk", "size": 2048, "browser_download_url": "https://github.com/dkvkvk/verba-folio/releases/download/android-v3.7.2/VerbaFolio-3.7.2-android-arm64.apk" },
              { "name": "SHA256SUMS.txt", "size": 100, "browser_download_url": "https://github.com/dkvkvk/verba-folio/releases/download/android-v3.7.2/SHA256SUMS.txt" }
            ]
          }
        ]
        """.trimIndent()

        val releases = Json.parseToJsonElement(raw).jsonArray
        val picked = AppUpdater.selectAndroidRelease(releases, currentVersion = "3.7.1")
        assertNotNull(picked)
        assertEquals("3.7.2", picked!!.version)
        assertEquals("android-v3.7.2", picked.tag)
        assertEquals("VerbaFolio-3.7.2-android-arm64.apk", picked.apkName)
        assertNotNull(picked.sumsUrl)

        assertNull(AppUpdater.selectAndroidRelease(releases, currentVersion = "3.7.2"))
        assertNull(AppUpdater.selectAndroidRelease(releases, currentVersion = "3.8.0"))
    }

    @Test fun downloadsAndVerifiesSha256AndRejectsTamperedApk() = runBlocking {
        val payload = "PK\u0003\u0004fake-android-apk-bytes-v3.7.2".toByteArray()
        val sha256 = MessageDigest.getInstance("SHA-256").digest(payload).joinToString("") { "%02x".format(it) }
        val sums = "$sha256  VerbaFolio-3.7.2-android-arm64.apk\n"

        val server = MockWebServer()
        server.start()
        try {
            server.enqueue(MockResponse().setBody(sums))
            server.enqueue(MockResponse().setBody(Buffer().write(payload)))

            val dir = Files.createTempDirectory("verba-update-test").toFile()
            val update = AppUpdate(
                version = "3.7.2",
                tag = "android-v3.7.2",
                releaseUrl = server.url("/releases/tag/android-v3.7.2").toString(),
                apkName = "VerbaFolio-3.7.2-android-arm64.apk",
                apkUrl = server.url("/download/VerbaFolio-3.7.2-android-arm64.apk").toString(),
                apkSize = payload.size.toLong(),
                sumsUrl = server.url("/download/SHA256SUMS.txt").toString(),
                notes = "test",
            )

            val file = AppUpdater.downloadAndVerify(dir, update, OkHttpClient())
            assertTrue(file.isFile)
            assertArrayEquals(payload, file.readBytes())

            // Now test SHA-256 mismatch rejection
            val badHash = "0".repeat(64)
            server.enqueue(MockResponse().setBody("$badHash  VerbaFolio-3.7.2-android-arm64.apk\n"))
            server.enqueue(MockResponse().setBody(Buffer().write(payload)))
            try {
                AppUpdater.downloadAndVerify(dir, update, OkHttpClient())
                fail("Expected SHA-256 mismatch to throw")
            } catch (e: IllegalStateException) {
                assertTrue(e.message!!.contains("SHA-256"))
            }
            assertFalse(dir.resolve("updates/VerbaFolio-3.7.2-android-arm64.apk.part").exists())
        } finally {
            server.shutdown()
        }
    }

    @Test fun checksUpdatesViaAtomFeedWithoutApiRateLimitAndFallsBackToApi() = runBlocking {
        val server = MockWebServer()
        server.start()
        try {
            val base = server.url("/").toString().trimEnd('/')
            val releasePrefix = "$base/dkvkvk/verba-folio/releases/tag/"
            val downloadPrefix = "$base/dkvkvk/verba-folio/releases/download/"
            val atomXml = """
                <?xml version="1.0" encoding="UTF-8"?>
                <feed xmlns="http://www.w3.org/2005/Atom">
                  <entry>
                    <link rel="alternate" type="text/html" href="${releasePrefix}v3.9.0"/>
                    <title>Windows Only 3.9.0</title>
                  </entry>
                  <entry>
                    <link rel="alternate" type="text/html" href="${releasePrefix}android-v3.7.2"/>
                    <title>Verba Folio Android v3.7.2 &amp; Fix</title>
                  </entry>
                </feed>
            """.trimIndent()
            val winOnlyHtml = """<a href="/dkvkvk/verba-folio/releases/download/v3.9.0/CET-Practice-Setup-3.9.0-win-x64.exe">exe</a>"""
            val androidHtml = """
                <a href="/dkvkvk/verba-folio/releases/download/android-v3.7.2/SHA256SUMS.txt">SHA256SUMS.txt</a>
                <a href="/dkvkvk/verba-folio/releases/download/android-v3.7.2/VerbaFolio-3.7.2-android-arm64.apk">apk</a>
            """.trimIndent()

            // Primary path: Atom + expanded_assets (skips Windows-only v3.9.0, picks android-v3.7.2)
            server.enqueue(MockResponse().setBody(atomXml))
            server.enqueue(MockResponse().setBody(winOnlyHtml))
            server.enqueue(MockResponse().setBody(androidHtml))

            val picked = AppUpdater.checkLatest(
                currentVersion = "3.7.1",
                apiUrl = "$base/api/releases",
                atomUrl = "$base/releases.atom",
                expandedAssetsPrefix = "$base/expanded_assets/",
                http = OkHttpClient(),
                trustedDownloadPrefix = downloadPrefix,
                trustedReleasePrefix = releasePrefix,
                downloadOrigin = base,
            )
            assertNotNull(picked)
            assertEquals("3.7.2", picked!!.version)
            assertEquals("android-v3.7.2", picked.tag)
            assertEquals("VerbaFolio-3.7.2-android-arm64.apk", picked.apkName)
            assertEquals("Verba Folio Android v3.7.2 & Fix", picked.notes)
            assertEquals("${downloadPrefix}android-v3.7.2/SHA256SUMS.txt", picked.sumsUrl)

            // Fallback path: Atom fails -> falls back to GitHub API JSON
            val apiJson = """
                [
                  {
                    "tag_name": "android-v3.8.0",
                    "draft": false,
                    "prerelease": false,
                    "html_url": "${releasePrefix}android-v3.8.0",
                    "body": "API fallback release",
                    "assets": [
                      { "name": "VerbaFolio-3.8.0-android-arm64.apk", "size": 4096, "browser_download_url": "${downloadPrefix}android-v3.8.0/VerbaFolio-3.8.0-android-arm64.apk" }
                    ]
                  }
                ]
            """.trimIndent()
            server.enqueue(MockResponse().setResponseCode(503))
            server.enqueue(MockResponse().setBody(apiJson))

            val fallback = AppUpdater.checkLatest(
                currentVersion = "3.7.1",
                apiUrl = "$base/api/releases",
                atomUrl = "$base/releases.atom",
                expandedAssetsPrefix = "$base/expanded_assets/",
                http = OkHttpClient(),
                trustedDownloadPrefix = downloadPrefix,
                trustedReleasePrefix = releasePrefix,
                downloadOrigin = base,
            )
            assertNotNull(fallback)
            assertEquals("3.8.0", fallback!!.version)
        } finally {
            server.shutdown()
        }
    }
}
