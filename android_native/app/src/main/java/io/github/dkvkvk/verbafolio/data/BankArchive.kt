package io.github.dkvkvk.verbafolio.data

import io.github.dkvkvk.verbafolio.data.Assets.Companion.copyBounded
import java.io.File
import java.io.InputStream
import java.util.zip.ZipInputStream

internal object BankArchive {
    // The official 28 MiB download expands to a 122.5 MiB database and 46 figures.
    const val MIN_SPACE = 150L * 1024 * 1024
    private const val MAX_DATABASE = 192L * 1024 * 1024
    private const val MAX_ARCHIVE = 256L * 1024 * 1024
    private val image = Regex("[A-Za-z0-9_.-]+\\.(?:png|jpe?g|gif|webp)", RegexOption.IGNORE_CASE)

    fun unpack(input: InputStream, staging: File): File {
        check(staging.usableSpace >= MIN_SPACE) { "空间不足，解压题库还需约 150 MiB 可用空间。" }
        var remaining = MAX_ARCHIVE
        var entries = 0
        var figures = 0
        val database = File(staging, "cet6.db")
        ZipInputStream(input.buffered()).use { zip ->
            while (true) {
                val entry = zip.nextEntry ?: break
                require(++entries <= 1024) { "素材包文件过多。" }
                val name = entry.name.removePrefix("CET-Practice/_internal/")
                require(!name.startsWith("/") && '\\' !in name && ".." !in name.split('/')) { "素材包路径无效。" }
                val target = when {
                    entry.isDirectory -> null
                    name == "seed/cet6.db" -> database
                    name.removePrefix("frontend/dist/").startsWith("kaoyan-assets/") -> {
                        val filename = name.substringAfterLast('/')
                        require(image.matches(filename) && ++figures <= 500) { "题图文件无效。" }
                        File(staging, filename)
                    }
                    else -> null
                }
                if (target == null) {
                    val buffer = ByteArray(8192)
                    while (true) {
                        val count = zip.read(buffer)
                        if (count < 0) break
                        remaining -= count
                        require(remaining >= 0) { "解压总量超过上限。" }
                    }
                    continue
                }
                require(!target.exists()) { "素材包内有重复文件。" }
                val limit = if (target == database) MAX_DATABASE else 5L * 1024 * 1024
                target.outputStream().use { zip.copyBounded(it, minOf(limit, remaining)) }
                require(target.length() > 0) { "素材包中存在空文件。" }
                remaining -= target.length()
            }
        }
        require(database.isFile && figures == 46) { "题库或题图不完整，请使用 v1.5.0 完整真题包。" }
        return database
    }
}
