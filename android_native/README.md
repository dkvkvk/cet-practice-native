# 素笺研习 · Android 原生版 3.8.0

应用 ID 为 `io.github.dkvkvk.verbafolio`。支持 Android 8.0（API 26）及以上，目标 API 35。界面由 Kotlin、Jetpack Compose、Material 3 和 Material 3 Adaptive 构建。阅读划词使用 Android 原生文本选择控件。

## 写译专项

点「真题 → 写译专项」，可筛选 491 道真题任务、随机抽题或创建自拟题。手机上下滚动看原文和稿件，平板宽屏分栏独立滚动。点「高分表达」拉起原生底部面板，在光标处插入短语。原卷插图可放大。题干、参考作答和表达库随安装包提供，题图首次使用时加载。

开启倒计时后可暂停或重置。写作中自动保存草稿，点「保存稿件」保留这一版。点「完成与复盘」查看离线提示、参考作答、五维自评、历史趋势与任意两稿的差异。选词可查义和收藏。点「复制 AI 批改提示词」后自行选择粘贴位置，应用不会自动发送习作。

记录使用 Room 中的 `web_records.compositions`，与 Web 和 Qt 共用题目标识。扩展字段均可省略。同步兼容样本位于 `app/src/test/resources/writing-vector.json`。

## 使用方式

- **第一次打开**就能浏览四级、六级、考研的 168 套试卷。选择年份和试卷后，仅获取这一套及其题图。打开过且题图已齐的试卷可以从「已离线」筛选中找到。目录、核心词表和听力清单内置，无需登录。
- **手机阅读**时原文始终在上方。上下拖动答题卡把手改变比例，点把手可收起或展开，左右滑动切换小题。点原文中的空格可定位到对应题号。选过的词会标上题号，回到原题再点一次可取消。点题图可全屏双指缩放。
- **平板与分屏**按窗口宽度切换底栏和导航侧栏。宽屏阅读采用原文和答题卡分别滚动的双栏。大题进度、选项和写译草稿保存在本机。用「判分」提交当前大题，或用「交卷」查看整卷报告。
- **离线管理**可从首页、真题文库或「我的」进入。整库含 168 套真题和 46 张题图，下载约 28.4 MiB，安装时请预留 180 MiB。支持断点续传、缓存文件继续安装和系统文件选择器导入 `cet-question-bank-v1.5.0.zip`。清理素材会保留学习记录和笔记。
- **听力**按套播放。95 套含听力的试卷共用 76 条录音，全部约 839 MiB。录音可在播放条单独缓存，或在离线管理按年份多选下载。精听面板提供无变调倍速、前后 3 秒、A–B 复读、按题组跳转、听写核对和漏词收录。官方时间点对应题组，逐句听写请自行圈定复读片段。系统锁屏控制由 Media3 提供。
- **背词**支持按 20 词一章续学。点「换词书」可按需加载 12 本词书，也可在离线管理多选。卡片翻面后左滑标记还不熟，右滑标记记得。支持释义、拼写、听写、到期复习和错词重练。首次听发音会获取并缓存语音，断网时可用已安装的系统英语语音包。
- **复习**按考试和题型筛选错题、收藏与摘抄。重做会隐藏上次答案，答对后移入已掌握，再次答错会回到待复习。长按原文可查本地词义、用三色高亮、添加批注或将原句收入个人词本。词本支持搜索、修改释义和标签、返回原题。
- **备份和同步**通过系统文件选择器读写明文或加密 JSON。未交卷的客观题选项与当前页只存本机，提交后生成跨端作答记录。GitHub Gist 可填现有私密 Gist 编号，也可自动寻找同名档案。WebDAV 目录会使用 `verba-folio-sync.json`，也可填完整 JSON 地址。两种云端同步均需填写与其他设备相同的口令。账户凭证和口令在本次设置页面内使用，Gist 编号可记在本机。
- **应用内检查更新**（`v3.8.0` 升级）：在「我的 → 软件更新」优先通过无 API 限流的 `releases.atom` 与 `expanded_assets` 检索最新 Android 正式版（自动跳过非 Android 发布，并保留 GitHub API 自动降级），解决移动网络/共享 IP 下的 HTTP 403 问题；下载时严格校验受信任域名与 `SHA256SUMS.txt` 哈希，通过 `FileProvider` 调起系统安装器完成覆盖升级，并提供「打开 Releases」兜底跳转。

## 工程结构

| 层 | 职责 |
| --- | --- |
| `data/` | 单卷 JSON 和 SQLite 查询、Room 快照与练习草稿（`JournalMode.TRUNCATE`）、WorkManager 下载队列、加密同步、Media3 播放与缓存、GitHub Releases 应用内更新校验（`AppUpdater.kt`） |
| `domain/` | 题型分组与评分、听写与拼写对齐、SRS 调度、错题与学习记录合并 |
| `ui/` | 页面状态与 ViewModel、窗口自适应导航、练习界面和主题 |

Gradle 只收集核心词表、轻量真题目录、词书与听力清单、题组时间点。应用直接解析 JSON 和 SQLite，界面没有 WebView 或网页运行时。题目沿用原有 UID，阅读标注沿用整卷 UTF-16 偏移。跨端档案沿用 `verba-folio-sync-1` 和 `verba-folio-encrypted-1`。`CloudProvider` 是其他同步通道的接入点。

## 本地构建

使用 JDK 17，在 Android SDK 安装平台 35 和 Build Tools 35.0.0，并设置 `ANDROID_HOME` 或在 `local.properties` 中填写 SDK 路径。从仓库根目录执行以下命令。

```bash
cd android_native
./gradlew testDebugUnitTest
./gradlew assembleRelease assembleDebug
```

Windows PowerShell 使用 `.\gradlew.bat testDebugUnitTest assembleRelease assembleDebug`。无生产密钥时，可安装的包为 `app/build/outputs/apk/debug/app-debug.apk`。

正式构建启用 R8 和资源压缩，面向 arm64-v8a。Debug 构建保留模拟器所需架构。

### 完整素材回归

使用支持 SQLite 反序列化的 Python 3.11 或更高版本，在 `android_native` 目录执行以下命令。

```bash
python3 prepare-fixtures.py
./gradlew testDebugUnitTest lintDebug --rerun-tasks
```

脚本校验 v1.5.0 题库包和一套真实录音，生成 168 个单卷 JSON、46 张题图并准备 12 本词书。素材放在忽略的 `.tooling/` 中，不随应用打包。素材齐备后可用 `python3 prepare-fixtures.py --offline` 离线重建。缺少真实样本时只跳过相应测试。

回归覆盖 Android 8、14、15 上的 Room 迁移、跨端加密向量、SRS、LWW、作答与重做、图片重试、断点续传、Media3 读取与定位、应用内更新版本比较与 SHA-256 校验（`UpdaterTest.kt`）。Robolectric 在原生图形模式运行 Compose 交互测试，截图保存到 `app/build/reports/screens/`。系统锁屏、耳机、真实扬声器输出及在线云账户仍需设备验收。

## GitHub Actions 出包

`.github/workflows/android-native.yml` 在 Ubuntu 上先运行 JVM 单测，再构建 APK 并校验签名。手动触发时默认执行完整素材检查，可取消 `verify_content` 以跳过外部素材准备。下载 `VerbaFolio-Android` artifact 可获得 APK 和 `SHA256SUMS.txt`，另一个 `VerbaFolio-Android-Checks` artifact 提供测试报告与截图。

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
