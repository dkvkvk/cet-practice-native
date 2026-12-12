package io.github.dkvkvk.verbafolio.ui

import android.content.Intent
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import io.github.dkvkvk.verbafolio.data.AppUpdater
import io.github.dkvkvk.verbafolio.data.UpdateUiState
import java.time.LocalDate

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun SettingsPage(model: FolioModel) {
    val palette by model.theme.collectAsStateWithLifecycle()
    val scheme by model.mode.collectAsStateWithLifecycle()
    val scale by model.scale.collectAsStateWithLifecycle()
    val goal by model.goal.collectAsStateWithLifecycle()
    val gist by model.gist.collectAsStateWithLifecycle()
    val audioBase by model.audioBase.collectAsStateWithLifecycle()
    val loading by model.loading.collectAsStateWithLifecycle()
    val updateState by model.updateState.collectAsStateWithLifecycle()
    val context = LocalContext.current
    var passphrase by remember { mutableStateOf("") }
    var cloudPhrase by remember { mutableStateOf("") }
    var token by remember { mutableStateOf("") }
    var cloudMode by rememberSaveable { mutableStateOf("gist") }
    var target by rememberSaveable(cloudMode, gist) { mutableStateOf(if (cloudMode == "gist") gist else "") }
    var username by rememberSaveable { mutableStateOf("") }
    var optionalAudio by rememberSaveable(audioBase) { mutableStateOf(audioBase) }
    var advanced by rememberSaveable { mutableStateOf(false) }
    val export = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/json")) { uri ->
        uri?.let { model.export(it, passphrase) }
    }
    val import = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        uri?.let { model.import(it, passphrase) }
    }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(PageSpace),
        verticalArrangement = Arrangement.spacedBy(13.dp)) {
        Heading("我的", "素笺研习 · " + io.github.dkvkvk.verbafolio.BuildConfig.VERSION_NAME)
        FilledTonalButton({ model.offline.value = true }, Modifier.fillMaxWidth()) { Text("离线管理 · 真题、词书和听力") }
        StudyCard {
            Text("外观", style = MaterialTheme.typography.titleLarge)
            Row(horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                listOf("paper" to "暖纸", "moss" to "青苔").forEach { (key, label) ->
                    FilterChip(palette == key, { model.appearance(palette = key) }, { Text(label) })
                }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                listOf("system" to "跟随系统", "light" to "浅色", "dark" to "深色").forEach { (key, label) ->
                    FilterChip(scheme == key, { model.appearance(scheme = key) }, { Text(label) })
                }
            }
            Text("阅读字号")
            Row(horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                listOf(.9f to "小", 1f to "标准", 1.2f to "大").forEach { (size, label) ->
                    FilterChip(scale == size, { model.appearance(size = size) }, { Text(label) })
                }
            }
            Text("每日词汇目标")
            FlowRow(horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                listOf(10, 20, 30, 50).forEach { value ->
                    FilterChip(goal == value, { model.goal(value) }, { Text("$value 词") })
                }
            }
        }
        StudyCard {
            Text("文件备份", style = MaterialTheme.typography.titleLarge)
            Text("填写口令可导出加密备份。导入加密备份时请输入原口令。")
            OutlinedTextField(passphrase, { passphrase = it }, label = { Text("备份口令（可选）") },
                visualTransformation = PasswordVisualTransformation(), singleLine = true, modifier = Modifier.fillMaxWidth())
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button({ export.launch("verba-folio-backup-${LocalDate.now()}.json") }) { Text("导出备份") }
                OutlinedButton({ import.launch(arrayOf("application/json", "text/plain", "application/octet-stream")) }) { Text("导入备份") }
            }
        }
        StudyCard {
            Text("跨端加密同步", style = MaterialTheme.typography.titleLarge)
            Row(horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                FilterChip(cloudMode == "gist", { cloudMode = "gist" }, { Text("GitHub Gist") })
                FilterChip(cloudMode == "webdav", { cloudMode = "webdav" }, { Text("WebDAV") })
            }
            OutlinedTextField(target, { target = it }, label = { Text(if (cloudMode == "gist") "Gist 编号（可留空）" else "WebDAV HTTPS 地址") },
                modifier = Modifier.fillMaxWidth(), singleLine = true)
            if (cloudMode == "webdav") OutlinedTextField(username, { username = it }, label = { Text("用户名") }, singleLine = true)
            OutlinedTextField(token, { token = it }, label = { Text(if (cloudMode == "gist") "GitHub 令牌" else "WebDAV 密码") },
                modifier = Modifier.fillMaxWidth(), visualTransformation = PasswordVisualTransformation(), singleLine = true)
            OutlinedTextField(cloudPhrase, { cloudPhrase = it }, label = { Text("与其他设备相同的同步口令") },
                modifier = Modifier.fillMaxWidth(), visualTransformation = PasswordVisualTransformation(), singleLine = true)
            Button({ model.sync(cloudMode, target, username, token, cloudPhrase) }, enabled = !loading) { Text("加密同步") }
        }
        StudyCard {
            Text("软件更新", style = MaterialTheme.typography.titleLarge)
            Text("当前版本 ${io.github.dkvkvk.verbafolio.BuildConfig.VERSION_NAME} · 从 GitHub Releases 检查正式版并校验 SHA-256。",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            when (val st = updateState) {
                is UpdateUiState.Idle -> {}
                is UpdateUiState.Checking -> Text("正在检查更新…")
                is UpdateUiState.UpToDate -> Text("当前已是最新版本（${st.current}）。", color = MaterialTheme.colorScheme.primary)
                is UpdateUiState.Available -> {
                    Text("发现新版本 ${st.update.version}（${st.update.tag}）", style = MaterialTheme.typography.titleMedium,
                        color = MaterialTheme.colorScheme.primary)
                    if (st.update.notes.isNotBlank()) {
                        Text(st.update.notes, style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button({ model.downloadUpdate(st.update) }) { Text("下载并校验更新") }
                        OutlinedButton({
                            runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(st.update.releaseUrl))) }
                        }) { Text("查看详情") }
                    }
                }
                is UpdateUiState.Downloading -> {
                    Text("正在下载 ${st.update.version}（${(st.progress * 100).toInt()}%）…")
                    LinearProgressIndicator(progress = { st.progress }, modifier = Modifier.fillMaxWidth())
                }
                is UpdateUiState.Ready -> {
                    Text("新版本 ${st.update.version} 已通过 SHA-256 校验，可覆盖安装（保留学习数据）。",
                        color = MaterialTheme.colorScheme.primary)
                    Button({
                        runCatching { AppUpdater.launchInstaller(context, st.file) }
                            .onFailure { model.messages.tryEmit("无法拉起安装器，请点击「打开 Releases」手动安装。") }
                    }) { Text("安装更新") }
                }
                is UpdateUiState.Error -> Text(st.message, color = MaterialTheme.colorScheme.error)
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button({ model.checkUpdate() },
                    enabled = updateState !is UpdateUiState.Checking && updateState !is UpdateUiState.Downloading) { Text("检查更新") }
                OutlinedButton({
                    runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(AppUpdater.RELEASES_URL))) }
                }) { Text("打开 Releases") }
            }
        }
        StudyCard {
            TextButton({ advanced = !advanced }) { Text(if (advanced) "收起高级设置" else "高级设置") }
            if (advanced) {
                OutlinedTextField(optionalAudio, { optionalAudio = it }, label = { Text("自定义音频 HTTPS 目录") }, modifier = Modifier.fillMaxWidth())
                TextButton({ model.audioBase(optionalAudio) }) { Text("保存音频地址") }
            }
        }
    }
}
