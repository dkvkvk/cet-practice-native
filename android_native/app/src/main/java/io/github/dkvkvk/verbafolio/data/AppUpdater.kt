package io.github.dkvkvk.verbafolio.data

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.core.content.FileProvider
import io.github.dkvkvk.verbafolio.BuildConfig
import io.github.dkvkvk.verbafolio.domain.num
import io.github.dkvkvk.verbafolio.domain.str
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.*
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.security.MessageDigest
import java.util.concurrent.TimeUnit

data class AppUpdate(
    val version: String,
    val tag: String,
    val releaseUrl: String,
    val apkName: String,
    val apkUrl: String,
    val apkSize: Long,
    val sumsUrl: String?,
    val notes: String,
)

sealed interface UpdateUiState {
    data object Idle : UpdateUiState
    data object Checking : UpdateUiState
    data class UpToDate(val current: String) : UpdateUiState
    data class Available(val update: AppUpdate) : UpdateUiState
    data class Downloading(val update: AppUpdate, val progress: Float) : UpdateUiState
    data class Ready(val update: AppUpdate, val file: File) : UpdateUiState
    data class Error(val message: String) : UpdateUiState
}

object AppUpdater {
    const val REPOSITORY = "dkvkvk/verba-folio"
    const val RELEASES_URL = "https://github.com/$REPOSITORY/releases"
    const val API_RELEASES_URL = "https://api.github.com/repos/$REPOSITORY/releases?per_page=15"
    private const val TRUSTED_DOWNLOAD_PREFIX = "https://github.com/$REPOSITORY/releases/download/"
    private const val TRUSTED_RELEASE_PREFIX = "https://github.com/$REPOSITORY/releases/tag/"
    private const val MAX_APK_BYTES = 150L * 1024 * 1024
    private const val MAX_SUMS_BYTES = 64L * 1024
    private val VERSION_RE = Regex("""(?:android-)?v?(\d+)\.(\d+)\.(\d+)""")
    private val ARM64_APK_RE = Regex("""^VerbaFolio-[0-9][A-Za-z0-9.-]*-android-arm64\.apk$""")
    private val ANY_APK_RE = Regex("""^VerbaFolio-[0-9][A-Za-z0-9.-]*-android-[A-Za-z0-9.-]+\.apk$""")

    private val client = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(45, TimeUnit.SECONDS)
        .followRedirects(true)
        .build()

    fun parseVersion(raw: String): List<Int>? {
        val m = VERSION_RE.find(raw.trim()) ?: return null
        return listOf(m.groupValues[1].toInt(), m.groupValues[2].toInt(), m.groupValues[3].toInt())
    }

    fun compareVersions(a: List<Int>, b: List<Int>): Int {
        for (i in 0 until maxOf(a.size, b.size)) {
            val diff = a.getOrElse(i) { 0 } - b.getOrElse(i) { 0 }
            if (diff != 0) return diff
        }
        return 0
    }

    fun parseSha256Sums(text: String, fileName: String): String? {
        for (line in text.lineSequence()) {
            val trimmed = line.trim()
            if (trimmed.isEmpty()) continue
            val parts = trimmed.split(Regex("""\s+"""), limit = 2)
            if (parts.size == 2 && parts[0].matches(Regex("""^[0-9a-fA-F]{64}$"""))) {
                val target = parts[1].removePrefix("*").trim()
                if (target == fileName) return parts[0].lowercase()
            }
        }
        return null
    }

    fun selectAndroidRelease(
        releases: JsonArray,
        currentVersion: String = BuildConfig.VERSION_NAME,
        trustedDownloadPrefix: String = TRUSTED_DOWNLOAD_PREFIX,
        trustedReleasePrefix: String = TRUSTED_RELEASE_PREFIX,
    ): AppUpdate? {
        val current = parseVersion(currentVersion) ?: return null
        var best: Pair<List<Int>, AppUpdate>? = null

        for (element in releases) {
            val rel = element as? JsonObject ?: continue
            if (rel["draft"]?.jsonPrimitive?.booleanOrNull == true) continue
            if (rel["prerelease"]?.jsonPrimitive?.booleanOrNull == true) continue

            val tag = rel.str("tag_name")
            val versionParts = parseVersion(tag) ?: continue
            if (compareVersions(versionParts, current) <= 0) continue

            val releaseUrl = rel.str("html_url")
            if (!releaseUrl.startsWith(trustedReleasePrefix)) continue

            val assets = (rel["assets"] as? JsonArray).orEmpty().mapNotNull { it as? JsonObject }
            val apk = assets.firstOrNull { ARM64_APK_RE.matches(it.str("name")) }
                ?: assets.firstOrNull { ANY_APK_RE.matches(it.str("name")) }
                ?: continue

            val apkUrl = apk.str("browser_download_url")
            if (!apkUrl.startsWith(trustedDownloadPrefix)) continue
            val apkSize = apk.num("size").toLong()
            if (apkSize <= 0L || apkSize > MAX_APK_BYTES) continue

            val sumsAsset = assets.firstOrNull { it.str("name") == "SHA256SUMS.txt" }
            val sumsUrl = sumsAsset?.str("browser_download_url")?.takeIf { it.startsWith(trustedDownloadPrefix) }

            val candidate = AppUpdate(
                version = versionParts.joinToString("."),
                tag = tag,
                releaseUrl = releaseUrl,
                apkName = apk.str("name"),
                apkUrl = apkUrl,
                apkSize = apkSize,
                sumsUrl = sumsUrl,
                notes = rel.str("body").lineSequence().map { it.trim() }.filter { it.isNotEmpty() }.take(4).joinToString("\n"),
            )
            if (best == null || compareVersions(versionParts, best.first) > 0) {
                best = versionParts to candidate
            }
        }
        return best?.second
    }

    suspend fun checkLatest(
        currentVersion: String = BuildConfig.VERSION_NAME,
        apiUrl: String = API_RELEASES_URL,
        http: OkHttpClient = client,
        trustedDownloadPrefix: String = TRUSTED_DOWNLOAD_PREFIX,
        trustedReleasePrefix: String = TRUSTED_RELEASE_PREFIX,
    ): AppUpdate? = withContext(Dispatchers.IO) {
        val req = Request.Builder()
            .url(apiUrl)
            .header("Accept", "application/vnd.github+json")
            .header("User-Agent", "VerbaFolio-Android/$currentVersion")
            .build()
        http.newCall(req).execute().use { res ->
            if (!res.isSuccessful) error("检查更新失败（HTTP ${res.code}），请稍后重试。")
            val body = res.body?.string() ?: error("更新服务未返回数据。")
            val array = Json.parseToJsonElement(body) as? JsonArray ?: error("更新清单格式无效。")
            selectAndroidRelease(array, currentVersion, trustedDownloadPrefix, trustedReleasePrefix)
        }
    }

    suspend fun downloadAndVerify(
        cacheDir: File,
        update: AppUpdate,
        http: OkHttpClient = client,
        onProgress: (Float) -> Unit = {},
    ): File = withContext(Dispatchers.IO) {
        val dir = File(cacheDir, "updates").apply { mkdirs() }
        val expectedHash = update.sumsUrl?.let { url ->
            val req = Request.Builder().url(url).header("User-Agent", "VerbaFolio-Android/${BuildConfig.VERSION_NAME}").build()
            http.newCall(req).execute().use { res ->
                if (!res.isSuccessful) error("无法下载校验文件 SHA256SUMS.txt（HTTP ${res.code}）。")
                val bytes = res.body?.byteStream()?.use { stream ->
                    val buf = java.io.ByteArrayOutputStream()
                    val chunk = ByteArray(4096)
                    var total = 0L
                    while (true) {
                        val read = stream.read(chunk)
                        if (read < 0) break
                        total += read
                        if (total > MAX_SUMS_BYTES) error("校验文件体积异常。")
                        buf.write(chunk, 0, read)
                    }
                    buf.toString(Charsets.UTF_8.name())
                } ?: error("校验文件为空。")
                parseSha256Sums(bytes, update.apkName) ?: error("SHA256SUMS.txt 中未找到 ${update.apkName}。")
            }
        }

        val target = File(dir, update.apkName)
        val part = File(dir, "${update.apkName}.part")
        if (part.exists()) part.delete()

        try {
            val req = Request.Builder().url(update.apkUrl).header("User-Agent", "VerbaFolio-Android/${BuildConfig.VERSION_NAME}").build()
            http.newCall(req).execute().use { res ->
                if (!res.isSuccessful) error("下载安装包失败（HTTP ${res.code}）。")
                val body = res.body ?: error("安装包响应为空。")
                val expectedLength = body.contentLength().takeIf { it > 0 } ?: update.apkSize
                val digest = MessageDigest.getInstance("SHA-256")
                var total = 0L
                body.byteStream().use { input ->
                    part.outputStream().use { output ->
                        val buf = ByteArray(16384)
                        while (true) {
                            val read = input.read(buf)
                            if (read < 0) break
                            total += read
                            if (total > MAX_APK_BYTES) error("安装包超过安全体积上限。")
                            digest.update(buf, 0, read)
                            output.write(buf, 0, read)
                            if (expectedLength > 0) onProgress((total.toFloat() / expectedLength).coerceIn(0f, 1f))
                        }
                    }
                }
                if (update.apkSize > 0 && total != update.apkSize) {
                    error("安装包大小校验失败（期望 ${update.apkSize} B，实际 $total B）。")
                }
                val actualHash = digest.digest().joinToString("") { "%02x".format(it) }
                if (expectedHash != null && actualHash != expectedHash) {
                    error("安装包 SHA-256 校验失败，已自动删除。")
                }
            }
            if (target.exists()) target.delete()
            if (!part.renameTo(target)) error("无法保存下载的安装包。")
            target
        } catch (t: Throwable) {
            part.delete()
            throw t
        }
    }

    fun launchInstaller(context: Context, apkFile: File) {
        val uri: Uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", apkFile)
        val intent = Intent(Intent.ACTION_VIEW).apply {
            setDataAndType(uri, "application/vnd.android.package-archive")
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        context.startActivity(intent)
    }
}
