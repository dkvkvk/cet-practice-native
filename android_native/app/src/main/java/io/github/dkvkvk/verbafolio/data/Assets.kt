package io.github.dkvkvk.verbafolio.data

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import io.github.dkvkvk.verbafolio.domain.str
import io.github.dkvkvk.verbafolio.domain.Word
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.*
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.io.InputStream
import java.net.URI
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest
import java.util.concurrent.TimeUnit

@Serializable
data class Track(val filename: String, val url: String, val bytes: Long, val duration: Double, val sha256: String)
@Serializable
data class TrackManifest(val version: Int, val tracks: Map<String, Track>, val defaultBase: String = "") {
    fun find(path: String?): Track? = tracks[path?.replace('\\', '/')]
}
@Serializable
data class Book(val id: String, val name: String, val length: Int, val url: String)

object Sources {
    const val PAGES = "https://dkvkvk.github.io/verba-folio/"
    const val RELEASE = "https://github.com/dkvkvk/verba-folio/releases/download/cet-content-v1.5.0/"
    val mirrors = listOf("https://gh-proxy.com/", "https://ghfast.top/")
    private val filename = Regex("[a-z0-9-]+\\.m4a")
    fun https(raw: String): URI {
        val uri = URI(raw)
        require(uri.scheme.equals("https", true) && uri.host != null && uri.rawUserInfo == null && uri.fragment == null &&
            uri.port != 0 && raw.none { it.isWhitespace() || it == '\\' })
        return uri
    }
    fun audio(track: Track, defaultBase: String = "", preference: String = ""): List<String> {
        require(filename.matches(track.filename) && track.bytes in 1L..32L * 1024 * 1024 && track.duration > 0)
        val upstream = https(track.url)
        require(upstream.host.equals("github.com", true) && upstream.path.endsWith("/" + track.filename) && upstream.query == null)
        val roots = listOf(preference, defaultBase).mapNotNull { raw ->
            runCatching {
                val url = https(raw.trim())
                require(url.query == null)
                raw.trim().trimEnd('/') + "/" + track.filename
            }.getOrNull()
        }
        return (roots + (PAGES + "content/audio/" + track.filename) + mirrors.map { it + track.url } + track.url).distinct()
    }
}

class Assets(private val context: Context) {
    val json = Json { ignoreUnknownKeys = true }
    private val http = OkHttpClient.Builder().connectTimeout(7, TimeUnit.SECONDS).readTimeout(15, TimeUnit.SECONDS)
        .callTimeout(60, TimeUnit.SECONDS).build()
    private val cache = File(context.filesDir, "study-assets").also { it.mkdirs() }
    val manifest: TrackManifest by lazy {
        val saved = File(cache, "listening-manifest.json")
        val connectivity = context.getSystemService(ConnectivityManager::class.java)
        val validated = connectivity?.getNetworkCapabilities(connectivity.activeNetwork)
            ?.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED) == true
        fun parseManifest(raw: String) = json.decodeFromString<TrackManifest>(raw)
            .also { require(it.version == 1 && it.tracks.size == 76) }
        val remote = if (validated) runCatching {
            val raw = read(Sources.PAGES + "listening-manifest.json", 512 * 1024).decodeToString()
            parseManifest(raw).also { move(File(saved.path + ".part").apply { writeText(raw) }, saved) }
        }.getOrNull() else null
        remote ?: runCatching { parseManifest(saved.readText()) }.getOrNull() ?: parseManifest(asset("listening-manifest.json"))
    }
    val books by lazy { json.decodeFromString<List<Book>>(asset("dicts-catalog.json")) }
    fun asset(name: String): String = context.assets.open(name).bufferedReader().use { it.readText() }
    fun cachedAudio(track: Track): File? = audioFile(track).takeIf { it.isFile && it.length() == track.bytes }
    private fun audioFile(track: Track): File {
        require(Regex("[a-z0-9-]+\\.m4a").matches(track.filename) && Regex("[a-f0-9]{64}").matches(track.sha256))
        return File(cache, track.sha256 + "-" + track.filename)
    }
    fun saveAudio(track: Track, source: String, progress: (Float) -> Unit): File {
        val candidates = (listOf(source).filter { runCatching { Sources.https(it) }.isSuccess } + Sources.audio(track, manifest.defaultBase)).distinct()
        return download(audioFile(track), candidates, track.bytes, track.sha256, progress)
    }
    fun bankArchive(progress: (Float) -> Unit): File {
        val url = Sources.RELEASE + BANK_NAME
        return download(File(cache, BANK_NAME), listOf(url) + Sources.mirrors.map { it + url }, BANK_SIZE, BANK_HASH, progress)
    }
    fun pronunciation(word: String): File {
        val normalized = word.trim().take(160)
        require(normalized.isNotEmpty())
        val key = MessageDigest.getInstance("SHA-256").digest(normalized.toByteArray()).joinToString("") { "%02x".format(it.toInt() and 255) }
        val file = File(cache, "word-$key.mp3")
        if (file.isFile) return file
        val encoded = java.net.URLEncoder.encode(normalized, "UTF-8")
        val bytes = read("https://dict.youdao.com/dictvoice?audio=$encoded&type=2", 512 * 1024)
        require(bytes.size >= 100)
        val temporary = File(file.path + ".part").apply { writeBytes(bytes) }
        move(temporary, file)
        return file
    }
    fun dictionary(book: Book): List<Word> {
        require(Regex("[A-Za-z0-9_-]+").matches(book.id))
        val file = File(cache, "dict-" + book.id + ".json")
        fun parse(raw: String): List<Word> =
            Json.parseToJsonElement(raw).jsonArray.mapNotNull { entry ->
                val row = entry.jsonObject
                val name = row.str("name").ifBlank { row.str("word") }
                val trans = row["trans"]
                val meaning = if (trans is JsonArray) trans.filterIsInstance<JsonPrimitive>().joinToString("；") { it.content } else row.str("trans")
                name.takeIf { it.isNotBlank() }?.let { Word(it, meaning, row.str("usphone"), row.str("ukphone")) }
            }.also { require(it.size == book.length) { "词书条数校验失败。" } }
        if (file.isFile) runCatching { return parse(file.readText()) }
        val upstream = Sources.https(book.url)
        val parts = upstream.path.trimStart('/').split('/')
        require(upstream.host == "raw.githubusercontent.com" && parts.size == 6 && parts.take(2) == listOf("RealKai42", "qwerty-learner"))
        val cdn = "https://cdn.jsdelivr.net/gh/RealKai42/qwerty-learner@" + parts[2] + "/public/dicts/" + book.id + ".json"
        for (url in listOf(Sources.PAGES + "content/dicts/" + book.id + ".json", book.url, cdn)) {
            try {
                val raw = read(url, 12 * 1024 * 1024).decodeToString().removePrefix("\uFEFF")
                val parsed = parse(raw)
                val part = File(file.path + ".part").apply { writeText(raw) }
                move(part, file)
                return parsed
            } catch (_: Exception) { /* Try the next source. */ }
        }
        error("词书暂时无法加载，请联网后重试。")
    }

    private fun read(url: String, max: Int): ByteArray {
        Sources.https(url)
        return http.newCall(Request.Builder().url(url).build()).execute().use { response ->
            check(response.isSuccessful)
            val buffer = java.io.ByteArrayOutputStream()
            response.body!!.byteStream().copyBounded(buffer, max.toLong())
            buffer.toByteArray()
        }
    }
    private fun download(file: File, urls: List<String>, size: Long, hash: String, progress: (Float) -> Unit): File {
        if (file.isFile && file.length() == size && sha256(file) == hash) return file
        val part = File(file.path + ".part")
        if (part.length() == size && sha256(part) == hash) { move(part, file); return file }
        if (part.length() >= size) part.delete()
        var failure: Exception? = null
        for (url in urls) {
            try {
                Sources.https(url)
                val offset = part.length()
                val request = Request.Builder().url(url).header("Accept-Encoding", "identity")
                if (offset > 0) request.header("Range", "bytes=$offset-")
                http.newCall(request.build()).execute().use { response ->
                    val append = response.code == 206 && response.header("Content-Range")?.startsWith("bytes $offset-") == true
                    check(response.code == 200 || append) { "下载响应无效。" }
                    val already = if (append) offset else 0L
                    java.io.FileOutputStream(part, append).use { output ->
                        response.body!!.byteStream().copyBounded(output, size - already) {
                            progress((already + it).toFloat() / size.coerceAtLeast(1))
                        }
                    }
                }
                if (part.length() == size) {
                    if (sha256(part) == hash) { move(part, file); return file }
                    part.delete()
                }
            } catch (error: Exception) { failure = error }
        }
        throw IllegalStateException("下载未完成，可重试或选择本地素材。", failure)
    }
    companion object {
        const val BANK_NAME = "cet-question-bank-v1.5.0.zip"
        const val BANK_SIZE = 29_740_142L
        const val BANK_HASH = "df22ad30d792bbf79d9b4db9b84a49571b7930663e50cfb380df3834d11e07cc"
        fun move(from: File, to: File) {
            Files.move(from.toPath(), to.toPath(), StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE)
        }
        fun sha256(file: File): String = MessageDigest.getInstance("SHA-256").let { digest ->
            file.inputStream().buffered().use { input ->
                val buffer = ByteArray(65536)
                while (true) {
                    val size = input.read(buffer)
                    if (size < 0) break
                    digest.update(buffer, 0, size)
                }
            }
            digest.digest().joinToString("") { "%02x".format(it.toInt() and 255) }
        }
        fun InputStream.copyBounded(output: java.io.OutputStream, limit: Long, progress: (Long) -> Unit = {}) {
            var bytes = 0L
            val buffer = ByteArray(65536)
            while (true) {
                val read = read(buffer)
                if (read < 0) break
                bytes += read
                require(bytes <= limit) { "文件超过大小上限。" }
                output.write(buffer, 0, read)
                progress(bytes)
            }
        }
    }
}
