package io.github.dkvkvk.verbafolio.domain

import kotlinx.serialization.json.*

internal fun JsonObject.str(key: String) = (this[key] as? JsonPrimitive)?.contentOrNull.orEmpty()
internal fun JsonObject.num(key: String, fallback: Double = 0.0) = (this[key] as? JsonPrimitive)?.doubleOrNull ?: fallback
internal fun JsonObject.obj(key: String) = this[key] as? JsonObject ?: JsonObject(emptyMap())
internal fun JsonObject.items(key: String) = (this[key] as? JsonArray).orEmpty()
internal fun JsonObject.rows(key: String) = items(key).filterIsInstance<JsonObject>()
