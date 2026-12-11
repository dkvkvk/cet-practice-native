package io.github.dkvkvk.verbafolio.data

import io.github.dkvkvk.verbafolio.domain.str
import kotlinx.serialization.json.*
import java.nio.ByteBuffer
import java.nio.charset.CodingErrorAction
import java.security.SecureRandom
import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.PBEKeySpec
import javax.crypto.spec.SecretKeySpec

object Crypto {
    const val FORMAT = "verba-folio-encrypted-1"
    const val BACKUP_LIMIT = 32 * 1024 * 1024
    const val CLOUD_LIMIT = 9 * 1024 * 1024
    private const val ITERATIONS = 210_000
    private val random = SecureRandom()
    private val encoder = Base64.getEncoder()
    private val decoder = Base64.getDecoder()
    private fun key(passphrase: String, salt: ByteArray): SecretKeySpec {
        val spec = PBEKeySpec(passphrase.toCharArray(), salt, ITERATIONS, 256)
        return try {
            SecretKeySpec(SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded, "AES")
        } finally { spec.clearPassword() }
    }
    fun bytes(data: JsonObject, limit: Int): ByteArray = data.toString().toByteArray().also {
        require(it.size <= limit) { "档案超过大小上限。" }
    }
    fun parse(data: ByteArray, limit: Int = BACKUP_LIMIT): JsonObject {
        require(data.size <= limit) { "档案超过大小上限。" }
        val text = Charsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT).decode(ByteBuffer.wrap(data)).toString()
        return Json.parseToJsonElement(text).jsonObject
    }
    fun encrypt(payload: JsonObject, passphrase: String, limit: Int = BACKUP_LIMIT,
        salt: ByteArray = ByteArray(16).also(random::nextBytes),
        iv: ByteArray = ByteArray(12).also(random::nextBytes)): JsonObject {
        if (passphrase.isEmpty()) return payload.also { bytes(it, limit) }
        require(salt.size == 16 && iv.size == 12)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key(passphrase, salt), GCMParameterSpec(128, iv))
        return buildJsonObject {
            put("format", FORMAT); put("version", 1); put("kdf", "PBKDF2-SHA256")
            put("iterations", ITERATIONS); put("salt", encoder.encodeToString(salt))
            put("cipher", "AES-256-GCM"); put("iv", encoder.encodeToString(iv))
            put("ciphertext", encoder.encodeToString(cipher.doFinal(bytes(payload, limit))))
        }.also { bytes(it, limit) }
    }
    fun decrypt(wire: JsonObject, passphrase: String, limit: Int = BACKUP_LIMIT): JsonObject {
        bytes(wire, limit)
        if (wire.str("format") != FORMAT) return wire
        require(passphrase.isNotEmpty()) { "此档案已加密，请输入口令。" }
        require(wire["version"] == JsonPrimitive(1) && wire["iterations"] == JsonPrimitive(ITERATIONS) &&
            wire.str("kdf") == "PBKDF2-SHA256" && wire.str("cipher") == "AES-256-GCM") { "加密信封格式无效。" }
        fun decode(field: String, max: Int) = wire.str(field).let {
            require(it.isNotEmpty() && it.length <= max && it.length % 4 == 0) { "加密信封格式无效。" }
            decoder.decode(it).also { data -> require(encoder.encodeToString(data) == it) }
        }
        val salt = decode("salt", 24)
        val iv = decode("iv", 16)
        val encrypted = decode("ciphertext", limit)
        require(salt.size == 16 && iv.size == 12 && encrypted.size >= 16)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key(passphrase, salt), GCMParameterSpec(128, iv))
        val plain = try { cipher.doFinal(encrypted) } catch (failure: java.security.GeneralSecurityException) {
            throw IllegalArgumentException("口令错误，或加密档案已经损坏。", failure)
        }
        return parse(plain, limit).also { require(it.str("format") != FORMAT) }
    }
}
