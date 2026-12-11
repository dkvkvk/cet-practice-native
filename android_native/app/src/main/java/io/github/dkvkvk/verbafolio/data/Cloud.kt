package io.github.dkvkvk.verbafolio.data

import io.github.dkvkvk.verbafolio.domain.obj
import io.github.dkvkvk.verbafolio.domain.rows
import io.github.dkvkvk.verbafolio.domain.str
import kotlinx.serialization.json.*
import okhttp3.Credentials
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import java.io.ByteArrayOutputStream
import java.util.concurrent.TimeUnit
import io.github.dkvkvk.verbafolio.data.Assets.Companion.copyBounded

data class RemoteArchive(val payload: JsonObject?, val revision: String?, val locator: String = "")

interface CloudProvider {
    fun pull(): RemoteArchive
    fun push(payload: JsonObject, previous: RemoteArchive): String
}

private const val FILENAME = "verba-folio-sync.json"
private val jsonType = "application/json; charset=utf-8".toMediaType()
private val network = OkHttpClient.Builder().followRedirects(false).followSslRedirects(false)
    .callTimeout(35, TimeUnit.SECONDS).build()
private fun Response.data(limit: Int = Crypto.CLOUD_LIMIT): ByteArray = ByteArrayOutputStream().use { target ->
    body?.byteStream()?.copyBounded(target, limit.toLong())
    target.toByteArray()
}
private fun Response.checked() {
    check(isSuccessful) {
        when (code) {
            401, 403 -> "同步认证失败，请检查授权。"
            409, 412 -> "云端档案已更新，请重新同步。"
            else -> "同步请求失败 (HTTP $code)。"
        }
    }
}

class WebDav(base: String, private val user: String, private val password: String) : CloudProvider {
    private val target = Sources.https(base.trim()).let {
        require(it.rawQuery == null)
        if (it.path.endsWith(".json", true)) it.toString() else it.toString().trimEnd('/') + "/" + FILENAME
    }
    private fun request() = Request.Builder().url(target).apply {
        if (user.isNotEmpty() || password.isNotEmpty()) header("Authorization", Credentials.basic(user, password, Charsets.UTF_8))
    }
    override fun pull(): RemoteArchive = network.newCall(request().get().build()).execute().use {
        if (it.code == 404) RemoteArchive(null, null)
        else { it.checked(); RemoteArchive(it.data().takeIf(ByteArray::isNotEmpty)?.let(Crypto::parse), it.header("ETag")) }
    }
    override fun push(payload: JsonObject, previous: RemoteArchive): String {
        val request = request().apply {
            if (previous.revision != null) header("If-Match", previous.revision)
            else if (previous.payload == null) header("If-None-Match", "*")
        }.put(Crypto.bytes(payload, Crypto.CLOUD_LIMIT).toRequestBody(jsonType))
        network.newCall(request.build()).execute().use { it.checked() }
        return ""
    }
}

class GitHubGist(private val token: String, gistId: String) : CloudProvider {
    private var locator = gistId.trim()
    init {
        require(token.isNotBlank()) { "请填写具有 Gist 权限的令牌。" }
        require(locator.isEmpty() || Regex("[a-fA-F0-9]{5,64}").matches(locator)) { "Gist 编号无效。" }
    }
    private fun request(path: String) = Request.Builder().url("https://api.github.com/gists$path")
        .header("Authorization", "Bearer ${token.trim()}").header("Accept", "application/vnd.github+json")
        .header("X-GitHub-Api-Version", "2022-11-28")
    private fun discover(): String {
        for (page in 1..20) {
            val gists = network.newCall(request("?per_page=100&page=$page").get().build()).execute().use {
                it.checked(); Json.parseToJsonElement(it.data().decodeToString()).jsonArray.filterIsInstance<JsonObject>()
            }
            val found = gists.firstOrNull { it.obj("files").containsKey(FILENAME) &&
                (it["public"] as? JsonPrimitive)?.booleanOrNull == false }
            if (found != null) return found.str("id")
            if (gists.size < 100) return ""
        }
        error("请在设置中指定现有 Gist 编号。")
    }
    override fun pull(): RemoteArchive {
        if (locator.isEmpty()) locator = discover()
        if (locator.isEmpty()) return RemoteArchive(null, null)
        return network.newCall(request("/$locator").get().build()).execute().use {
            it.checked()
            val gist = Crypto.parse(it.data())
            require((gist["public"] as? JsonPrimitive)?.booleanOrNull == false) { "请选择私密 Gist。" }
            val file = gist.obj("files").obj(FILENAME)
            require(file.isNotEmpty()) { "此 Gist 没有素笺研习同步文件。" }
            val payload = if ((file["truncated"] as? JsonPrimitive)?.booleanOrNull == true) {
                val url = Sources.https(file.str("raw_url"))
                require(url.host == "gist.githubusercontent.com")
                network.newCall(Request.Builder().url(url.toString()).header("Authorization", "Bearer ${token.trim()}").build())
                    .execute().use { raw -> raw.checked(); Crypto.parse(raw.data()) }
            } else Crypto.parse(file.str("content").toByteArray())
            RemoteArchive(payload, gist.rows("history").firstOrNull()?.str("version")?.ifBlank { null } ?: it.header("ETag"), locator)
        }
    }
    override fun push(payload: JsonObject, previous: RemoteArchive): String {
        if (previous.locator.isNotEmpty()) {
            val current = pull()
            check(current.revision == previous.revision && current.payload == previous.payload) { "云端档案已更新，请再次同步。" }
        }
        val text = Crypto.bytes(payload, Crypto.CLOUD_LIMIT).decodeToString()
        val body = buildJsonObject {
            if (previous.locator.isEmpty()) { put("public", false); put("description", "Verba Folio sync") }
            putJsonObject("files") { putJsonObject(FILENAME) { put("content", text) } }
        }.toString().toRequestBody(jsonType)
        val call = if (previous.locator.isEmpty()) request("").post(body) else request("/${previous.locator}").patch(body)
        return network.newCall(call.build()).execute().use {
            it.checked(); Crypto.parse(it.data()).str("id").also { id -> check(id.isNotBlank()); locator = id }
        }
    }
}
