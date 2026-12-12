# 素笺研习 · Android 原生版

应用 ID 为 `io.github.dkvkvk.verbafolio`。支持 Android 8.0（API 26）及以上，目标 API 35。界面由 Kotlin、Jetpack Compose、Material 3 和 Material 3 Adaptive 构建。阅读划词使用 Android 原生文本选择控件。

## 使用方式

- **手机**使用底部导航。研习案台按大题切换，通过「查看原文与选项」打开可拖动的原文抽屉。
- **平板与分屏**根据窗口尺寸使用侧栏导航。Expanded 窗口中，原文和小题分别滚动。两栏、原文抽屉、导航方式随旋转和分屏调整。
- **安装真题库**。在案台点「下载真题」，应用校验并解压 v1.5.0 的题库与题图。也可通过系统文件选择器打开同一 Release 的 `cet-question-bank-v1.5.0.zip`。题库安装完毕后可离线做题。
- **听力与词书**。听力按套在线播放，支持倍速、A-B、锁屏媒体控制和校验后的单套缓存。核心词表随包提供。12 本精选词书按需加载后留在本机，发音可使用在线音频或设备上已安装的英文语音。
- **学习记录**。可按卷继续练习，选词填空会标出已选词和题号。原文长按后可查找本机词义、使用三色标注和添加批注。写译草稿及检查项逐次保存。
- **备份和同步**。通过系统文件选择器读写明文或加密 JSON。GitHub Gist 可填现有私密 Gist 编号，也可自动寻找同名档案。WebDAV 目录会使用 `verba-folio-sync.json`，也可填完整 JSON 地址。两种云端同步均需填写与其他设备相同的口令。账户凭证和口令在本次设置页面内使用，Gist 编号可记在本机。

## 工程结构

| 层 | 职责 |
| --- | --- |
| `data/` | 题库 ZIP 导入与 SQLite 只读查询、Room 学习快照事务、HTTP 与缓存、加密信封、Gist/WebDAV、Media3 服务 |
| `domain/` | 题型分组与评分、SRS 到期时间、学习记录与设备计数合并 |
| `ui/` | 页面状态与 ViewModel、窗口自适应导航、练习界面和主题 |

Gradle 从项目内已有的 `words.tsv`、`dicts-catalog.json` 和 `listening-manifest.json` 收集资源。题目沿用原有 UID，阅读标注沿用整卷 UTF-16 偏移。跨端档案沿用 `verba-folio-sync-1` 和 `verba-folio-encrypted-1`。`CloudProvider` 是其他同步通道的接入点。

## 本地构建

使用 JDK 17，在 Android SDK 安装平台 35 和 Build Tools 35.0.0，并设置 `ANDROID_HOME` 或在 `local.properties` 中填写 SDK 路径。从仓库根目录执行以下命令。

```bash
cd android_native
./gradlew testDebugUnitTest
./gradlew assembleRelease assembleDebug
```

Windows PowerShell 使用 `.\gradlew.bat testDebugUnitTest assembleRelease assembleDebug`。无生产密钥时，可安装的包为 `app/build/outputs/apk/debug/app-debug.apk`。

JVM 测试覆盖现有 Web Crypto 实现生成的中文与 emoji 向量、加密参数校验、SRS、分组判分、LWW、听力清单和候选源校验。Android 真机上的媒体后台行为、折叠屏和在线云账户需要设备验收。

## GitHub Actions 出包

`.github/workflows/android-native.yml` 在 Ubuntu 上先运行 JVM 单测，再构建 APK 并校验签名。下载 `VerbaFolio-Android` artifact 可获得 APK 和 `SHA256SUMS.txt`。

| 仓库 Secret | 内容 |
| --- | --- |
| `ANDROID_KEYSTORE_BASE64` | JKS 或 PKCS12 签名文件的 Base64 内容 |
| `ANDROID_KEYSTORE_PASSWORD` | 签名库密码 |
| `ANDROID_KEYSTORE_ALIAS` | 签名密钥别名 |
| `ANDROID_KEYSTORE_KEY_PASSWORD` | 签名密钥密码 |

上游仓库 `dkvkvk/verba-folio` 的 `main` 构建生成 `VerbaFolio-<VERSION>-android-arm64.apk`。工作流在 Gradle 编译结束后单独调用 `apksigner` 签名。缺少签名配置、签名不符或包名不符时会停止上传。拉取请求、其他分支和派生仓库生成 Debug 测试包。

### 正式版覆盖更新

- 从旧 Debug 版迁移时，在「设置 → 文件备份」导出 JSON 至系统文档目录，确认文件已保存并记住备份口令，再卸载旧版、安装正式版并导入。卸载会清除本机应用数据，题库等离线素材可重新下载。
- 后续更新安装较新构建的正式版即可。应用 ID 固定为 `io.github.dkvkvk.verbafolio`。正式证书 SHA-256 为 `a606d779fbc92003d28a55d413251cf84ca07a4689a6281623e9e57b3d6d60f7`。用 Android SDK 的 `apksigner verify --print-certs <APK>` 可复核证书。每个 APK 的文件校验值记录在 `SHA256SUMS.txt` 中。
- CI 的 `versionCode` 为 Gradle 中的基础版本号加上工作流运行编号。发布时保持基础版本号不降低。同一次运行的重试沿用原编号，如需新编号，请在 `main` 上发起新运行。迁移或重建工作流时，先核对上一次发布的版本号，必要时提高基础值。
- 密钥库、别名和口令须独立备份。恢复 Secrets 后通过 `workflow_dispatch` 在 `main` 验证，确认签名一致再分发。
