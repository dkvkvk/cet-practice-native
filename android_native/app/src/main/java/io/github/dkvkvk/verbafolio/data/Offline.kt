package io.github.dkvkvk.verbafolio.data

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.work.*
import io.github.dkvkvk.verbafolio.MainActivity
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import java.util.concurrent.TimeUnit

const val BANK = "bank"
private const val GROUP = "study-downloads"
private const val KEY = "asset"
private const val LABEL = "title"
private const val MESSAGE = "message"
private const val PERCENT = "percent"

data class Transfer(val state: WorkInfo.State, val percent: Int, val message: String) {
    val active get() = !state.isFinished
}

data class Resource(val id: String, val title: String, val bytes: Long, val installed: Long = 0, val partial: Long = 0) {
    val ready get() = installed > 0
    val remaining get() = if (ready) 0L else (bytes - partial).coerceAtLeast(0)
    val occupied get() = installed + partial
}

class OfflineQueue(context: Context) {
    private val manager = WorkManager.getInstance(context)
    val transfers = manager.getWorkInfosByTagFlow(GROUP).map { work ->
        work.sortedBy { info -> info.tags.firstOrNull { it.startsWith("time:") } }.associate { info ->
            val id = info.tags.first { it.startsWith("id:") }.removePrefix("id:")
            val state = info.state
            val text = when (state) {
                WorkInfo.State.SUCCEEDED -> "已完成"
                WorkInfo.State.CANCELLED -> "已暂停"
                WorkInfo.State.FAILED -> info.outputData.getString(MESSAGE) ?: "下载失败，请重试"
                WorkInfo.State.RUNNING -> info.progress.getString(MESSAGE) ?: "准备中"
                else -> when {
                    info.runAttemptCount > 0 -> "等待重试"
                    "wifi" in info.tags -> "排队中，需非计费网络"
                    "local" in info.tags -> "等待安装"
                    else -> "排队中，需网络"
                }
            }
            id to Transfer(state, info.progress.getInt(PERCENT, -1), text)
        }
    }

    fun enqueue(resource: Resource, wifi: Boolean, uri: Uri? = null) {
        val network = when {
            uri != null || resource.remaining == 0L -> NetworkType.NOT_REQUIRED
            wifi -> NetworkType.UNMETERED
            else -> NetworkType.CONNECTED
        }
        val request = OneTimeWorkRequestBuilder<AssetWorker>()
            .setInputData(workDataOf(KEY to resource.id, LABEL to resource.title, "uri" to uri?.toString()))
            .setConstraints(Constraints.Builder().setRequiredNetworkType(network).build())
            .addTag(GROUP).addTag("id:" + resource.id).addTag("time:" + System.currentTimeMillis())
            .addTag(when (network) {
                NetworkType.UNMETERED -> "wifi"
                NetworkType.NOT_REQUIRED -> "local"
                else -> "network"
            })
            .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 15, TimeUnit.SECONDS)
            .build()
        manager.enqueueUniqueWork("offline-" + resource.id, ExistingWorkPolicy.KEEP, request)
    }

    fun pause(id: String) { manager.cancelUniqueWork("offline-" + id) }
}

class AssetWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    private val label = inputData.getString(LABEL).orEmpty()
    private val notifications = context.getSystemService(NotificationManager::class.java)
    private val notificationId = id.hashCode()
    private val assets = Assets(context)
    private var lastPercent = -2
    private var lastStage = ""

    private fun update(stage: String, percent: Int = -1, complete: Boolean = false) {
        if (isStopped) throw CancellationException()
        if (lastStage == stage && lastPercent == percent) return
        lastStage = stage
        lastPercent = percent
        if (!complete) setProgressAsync(workDataOf(MESSAGE to stage, PERCENT to percent))
        if (Build.VERSION.SDK_INT >= 33 && applicationContext.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
            != PackageManager.PERMISSION_GRANTED) return
        if (percent > 0 && percent % 5 != 0) return
        val intent = PendingIntent.getActivity(applicationContext, 1, Intent(applicationContext, MainActivity::class.java)
            .setAction(MainActivity.OFFLINE).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        notifications.createNotificationChannel(NotificationChannel(GROUP, "离线下载", NotificationManager.IMPORTANCE_LOW))
        val notification = NotificationCompat.Builder(applicationContext, GROUP)
            .setContentTitle(label).setContentText(stage).setContentIntent(intent)
            .setSmallIcon(if (complete) android.R.drawable.stat_sys_download_done else android.R.drawable.stat_sys_download)
            .setOnlyAlertOnce(true).setOngoing(!complete).setAutoCancel(complete)
        if (!complete) notification.setProgress(100, percent.coerceAtLeast(0), percent < 0)
        // Keep only one completed download notice in the shade, even for a full batch.
        if (complete) notifications.cancel(notificationId)
        notifications.notify(if (complete) FINISHED_NOTICE else notificationId, notification.build())
    }

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val key = inputData.getString(KEY) ?: return@withContext Result.failure()
        val local = inputData.getString("uri")?.let(Uri::parse)
        val progress: (Float) -> Unit = { update("正在下载", if (it < 0) -1 else (it * 100).toInt()) }
        try {
            slots.withPermit {
                ensureActive()
                update("准备中")
                when {
                    key == BANK -> {
                        val bank = PaperBank(applicationContext)
                        if (!bank.ready) {
                            val remaining = if (local == null) Assets.BANK_SIZE - assets.bankPartial() else 0L
                            val required = BankArchive.MIN_SPACE + remaining
                            check(applicationContext.filesDir.usableSpace >= required) {
                                "空间不足，请至少预留 ${(required + 1_048_575) / 1_048_576} MiB。"
                            }
                            val input = if (local == null) assets.bankArchive(progress).inputStream()
                                else applicationContext.contentResolver.openInputStream(local) ?: error("请重新选择题库文件。")
                            bank.install(input) { update(it) }
                        }
                        assets.bankFile.delete()
                        java.io.File(assets.bankFile.path + ".part").delete()
                    }
                    key.startsWith("book:") -> assets.dictionary(assets.books.first { it.id == key.substringAfter(':') }, progress)
                    else -> {
                        val track = assets.manifest.tracks.values.first { it.filename == key }
                        val base = applicationContext.getSharedPreferences("folio", Context.MODE_PRIVATE).getString("audio-base", "").orEmpty()
                        val sources = Sources.audio(track, assets.manifest.defaultBase, base)
                        assets.saveAudio(track, sources.first(), progress)
                    }
                }
                ensureActive()
                update("已可离线使用", complete = true)
                Result.success()
            }
        } catch (cancel: CancellationException) {
            throw cancel
        } catch (error: Exception) {
            val retry = local == null && runAttemptCount < 2 && (error is java.io.IOException || error.cause is java.io.IOException)
            if (retry) {
                notifications.cancel(notificationId)
                Result.retry()
            } else {
                val message = when {
                    error is SecurityException -> "文件访问权限已过期，请重新选择。"
                    error.message?.contains("ENOSPC") == true -> "存储空间不足，请清理后重试。"
                    (error.message?.firstOrNull()?.code ?: 0) in 0x4e00..0x9fff -> error.message!!
                    local != null -> "文件无法读取，请检查题库版本。"
                    else -> "素材获取失败，请检查网络后重试。"
                }
                update(message, complete = true)
                Result.failure(workDataOf(MESSAGE to message))
            }
        } finally {
            if (isStopped) notifications.cancel(notificationId)
            if (local != null) runCatching {
                applicationContext.contentResolver.releasePersistableUriPermission(local, Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
        }
    }

    companion object {
        private val slots = Semaphore(2)
        private const val FINISHED_NOTICE = 734120
    }
}
