<p align="center"><img src="web/app-icon-192.png" width="80" alt="素笺研习 · Verba Folio 图标"></p>
<h1 align="center">素笺研习 · Verba Folio</h1>
<p align="center"><strong>离线优先的四六级 / 考研英语精读备考台 · Web PWA + Windows 原生桌面 + Android 纯原生手机/平板三端互通</strong></p>
<p align="center">
  <a href="https://dkvkvk.github.io/verba-folio/"><strong>打开在线网页版 ↗</strong></a>
  · <a href="https://github.com/dkvkvk/verba-folio/releases/latest"><strong>下载 Windows 安装版 (v3.8.0)</strong></a>
  · <a href="https://github.com/dkvkvk/verba-folio/releases/latest"><strong>下载 Android 原生版 (v3.8.0)</strong></a>
  · <a href="#界面预览">界面预览</a>
</p>

支持**大学英语四级（46 套）**、**六级（76 套）**与**考研英语（46 套）**真题，集**分大题精读作答、写译工坊、三色荧光标注与摘抄本、听力 A–B 复读与逐句听写、离线 SRS 间隔复习词卡、错题重做、AI 研习助教与端到端加密（E2EE）多端同步**于一体。零自建服务器、无账号绑定、无付费订阅，所有素材按需缓存，断网也可全程练习。

![素笺研习案台：听力精听、期刊排版原文与即时判分](docs/screenshots/workbench-light.png)

---

## 三端版本与下载

三端共享同一套 **`PBKDF2-SHA256 + AES-256-GCM`** 加密备份与云端同步协议，学习记录、生词本、错题与外观偏好可在电脑、网页、手机与平板间无缝接力。

| 平台 | 技术栈（均为纯原生，无套壳） | 当前版本 | 特点与获取方式 |
| :--- | :--- | :--- | :--- |
| **Web 网页版 / PWA** | 零依赖原生 HTML/CSS/ES Modules | `v3.8.0` | 打开即用，真题/题图/词书按需直载，76 套听力零配置多源播放与离线写译工坊 → [打开在线版 ↗](https://dkvkvk.github.io/verba-folio/) |
| **Windows 桌面版** | Python + PySide6 (Qt Widgets) + SQLite | `v3.8.0` | 独立安装包，自带运行时，支持写译专项、局域网同步、五通道云同步与内置自动更新 → [下载 Windows x64 `.exe`](https://github.com/dkvkvk/verba-folio/releases/latest) · [桌面说明](qt_desktop/README.md) |
| **Android 手机 / 平板** | Kotlin + Jetpack Compose + Media3 + Room | `v3.8.0` | **约 3 MB 纯原生 APK（零 WebView）**；手机单栏 / 平板横屏双栏、独立写译专项、锁屏听力、断点离线队列与免限流应用内更新 → [下载 Android `.apk`](https://github.com/dkvkvk/verba-folio/releases/latest) · [安卓说明](android_native/README.md) |

---

## 界面预览

### Web · 研习案台与写译工坊

| 分大题阅读 · 原文与共享词库 | 写译专项 · 题目、进度和表达抽屉 |
| --- | --- |
| ![六级选词填空双栏练习](docs/screenshots/web-reading-section.png) | ![四级写作与高分表达](docs/screenshots/web-writing-studio.png) |

<details>
<summary>查看学情析微与写译统计</summary>

![学习统计与七天复习负荷](docs/screenshots/web-vocab-analytics.png)

</details>

### Windows · 原生 Qt 桌面版

| 阅读练习与题号定位 | 写译工坊与多稿修订 |
| --- | --- |
| ![Windows 仔细阅读](docs/screenshots/windows-reading.png) | ![Windows 写作工作台](docs/screenshots/windows-writing-studio.png) |

### Android · 手机与平板

<table>
  <tr>
    <td width="25%" valign="top"><img src="docs/screenshots/android-phone-reading.png" alt="原文常驻和可拖动答题卡"><br>手机 · 左右滑动切题</td>
    <td width="25%" valign="top"><img src="docs/screenshots/android-phone-writing.png" alt="原生 Compose 写译工坊"><br>手机 · 计时写作</td>
    <td width="50%" valign="top"><img src="docs/screenshots/android-tablet-split.png" alt="平板独立滚动双栏"><br>平板 · 左侧精读，右侧作答</td>
  </tr>
</table>

截图使用独立的演示档案。Web 由 Playwright 在 1440 × 900 窗口采集，Windows 使用 Qt 窗口截图，Android 使用 Robolectric 原生图形模式渲染。预览展示本分支功能，已发布版本可能有所不同。

---

## 核心功能一览

### 写作与翻译专项 · 写译工坊

在 Web 或 Windows 侧栏点「写译专项」，在 Android 打开「真题 → 写译专项」。内置 **207 道写作、284 道翻译**，可按考试、题型、年份和进度筛选，也可随机抽题或自拟题目。

1. **起草**　按需开启 30 分钟计时，查看词数进度。七类离线表达支持中英文搜索，点击即可插入光标位置。草稿与原卷对应题目共用。
2. **自检**　点「完成与复盘」，对照范文或参考译文，检查段落、句长、实词重复、标点和大写。选中参考作答中的英文可查本地词义、加入词本。提示采用离线规则，不代表考试评分。
3. **修订**　从审题、结构、词汇、句式、语法五方面各评 0–3 分，保存反思和历次评分。在每次修改前后点「保存稿件」，即可任选两版查看词级增删。Web 和 Qt 可调用已配置的 AI 助教，Android 可复制含题目与习作的批改提示词。
4. **回顾**　学情或复习页汇总已练题数、最近十篇已评分习作的均分和当前稿累计词数。同题多次修订按一篇计算。

写译记录仍由 `web_records.compositions` 承载，使用 `paper_key` 与 `uid` 识别同一题。原有同步和加密格式不变。建议参与写译同步的设备均更新到包含工坊的版本，旧客户端重新保存档案时可能忽略新增字段。

### 1. 真题精读与分大题作答
- **题库覆盖**：四级 46 套（最新至 2026 年 6 月）、六级 76 套（最新至 2026 年 6 月）、考研英语 46 套（含英语一/二与早年统考）。
- **分大题沉浸排版**：按「写作 / 听力 / 选词填空 / 段落匹配 / 仔细阅读 / 翻译」分段切换并实时显示完成进度；宽屏/平板横屏采用左栏原文固定独立滚动 + 右栏作答，选词填空（A–O）采用紧凑多列词片网格并自动标记已用词与题号。
- **精读标注与摘抄本**：支持三色荧光高亮与随堂札记，跨卷「精读摘抄本」支持按颜色/试卷筛选、一键回跳原卷与导出 Markdown。
- **限时模考与自定义试卷**：支持分区倒计时自动交卷、写译自评清单，并支持导入/制作自定义试卷 JSON（[Schema](web/paper.schema.json)）或 ESQ 1.0/1.1 题库。

### 2. 听力精听与离线播放
- **开箱即听**：网页版与 Android 原生端均可直接流式播放 76 套真题听力（支持倍速、快退/快进、A–B 区间复读、逐句听写核对与句段跳转），并支持一键缓存单套听力供断网精听。
- **原生后台播放（Android）**：基于 AndroidX Media3 (ExoPlayer)，支持锁屏/通知栏控播与断点续传离线下载队列。

### 3. 拾词温故与学情复盘
- **内置词表 + 12 本扩展词书**：每章 20 词，支持闪卡自评、拼写/默写（含全隐/隐元音/隐辅音/随机隐藏）、选义速刷、形近词辨析与美英双音朗读。
- **真题上下文闭环**：在真题精读或听写中划词加入生词本时，自动保留原句出处，复习时可一键直达原题。
- **SRS 间隔复习与学情析微**：四阶段记忆分布、未来 7 天到期复习负荷预测、近 7/30 天错题复盘与 Anki TSV / Markdown 导出。

### 4. 多端加密同步与数据主权
- **本地加密备份**：三端均支持导出/导入明文或 **`PBKDF2-SHA256 + AES-256-GCM`** 加密备份 JSON，文件跨端完全互通。
- **端到端加密云同步**：支持 **GitHub 私密 Gist**、**WebDAV**（三端通用），桌面与网页端还支持 **GitHub 私有仓库 / Gitee 私有仓库 / 自定义 HTTP**，以及 Windows 局域网配对直传。口令与令牌仅保存在本机，云端只存密文。
- **内置安全检查更新**：Windows 桌面端与 Android 原生端均支持在设置页一键「检查更新」，下载前强制校验官方发布域、文件体积与 `SHA256SUMS.txt` 后覆盖升级，保留全部学习记录。

---

## 近期版本演进

- **全端 v3.8.0（2026-12）**：Web / Windows / Android 三端同步上线独立「写译专项（写译工坊）」（历年真题写作与翻译筛选、自定义题目、30 分钟计时与目标词数进度条、离线高分表达抽屉、离线自检、范文对照、五维 15 分制自评、多稿 Diff 与跨端同步）；Android 应用内检查更新改用无 API 限流的 `releases.atom` 主通道并保留 API 自动降级，彻底消除移动网络 HTTP 403。
- **Android v3.7.1（2026-12）**：新增 Android 应用内「检查更新」（SHA-256 校验 + `FileProvider` 一键覆盖安装）与 Room `JournalMode.TRUNCATE` 并发写入加固。
- **Android v3.7.0（2026-12）**：离线断点续传下载队列、Media3 持久化听力精听与句段导航、完整手机背词/复习/错题重做、真题附图缩放与固定正式证书签名。
- **全端 v3.6.0（2026-12）**：首发纯原生 Android 手机/平板端、全端统一新品牌图标、网页版分大题切换 + 左栏固定原文 + 选词紧凑网格、真题与 76 套听力开箱即用。

<details>
<summary><strong>查看历史版本更新（v3.0.0 – v3.5.1）</strong></summary>

- **v3.5.1**：仓库更名为 `dkvkvk/verba-folio`，同步迁移更新器与 Pages 地址。
- **v3.5.0**：双端 AES-256-GCM 加密本地备份、记忆曲线四档分布与 7 天负荷预测、Web 跨卷精读摘抄本。
- **v3.4.0**：研习案台制作试卷、形近词联想辨析、近 7/30 天复盘 Markdown 导出、五通道同步全面启用 E2EE。
- **v3.3.0**：逐句听写词级核对、云端同步变更预览与自动静默同步、生词本标签与 Anki TSV 导出。
- **v3.2.0**：五通道云端同步（Gist / GitHub / WebDAV / Gitee / 自定义 HTTP）、沉浸书斋（`Ctrl+Shift+Z`）与打印导出 PDF。
- **v3.1.0**：番茄专注钟、选义/闪卡速刷、Web 三色荧光标注与随堂札记。
- **v3.0.0**：今日日课三步清单、`Ctrl+K` 全局命令面板、实时合成专注白噪音、AI 研习助教与写译工坊。

</details>

---

## 进阶配置（可选）

<details>
<summary><strong>多通道云端同步配置与 Cloudflare Worker 示例</strong></summary>

各端配置同一同步目标与相同「同步口令」即可双向合并 `verba-folio-sync.json`：

| 通道 | 配置说明 |
| :--- | :--- |
| **GitHub 私密 Gist（推荐）** | 填写带 `gist` 权限的 Token，Gist ID 可留空自动创建（[生成 Token](https://github.com/settings/tokens/new?scopes=gist&description=Verba%20Folio%20Sync)）。 |
| **WebDAV** | 填写 HTTPS 目录（如 Alist / Nextcloud / 坚果云）、用户名与应用密码。 |
| **GitHub / Gitee 私有仓库** | 填写仓库 Token、`owner/repo`、分支与文件路径。 |
| **自定义 HTTP** | 填写 HTTPS 端点与可选 Bearer Token（支持 `ETag` / `If-Match` 冲突检测）。 |

> 网页版跨域同步需要服务端允许 `https://dkvkvk.github.io` 的 `GET / PUT / OPTIONS` CORS 请求。

```js
// Cloudflare Worker + KV 极简同步端点示例（绑定 KV: SYNC，Secret: TOKEN）
export default { async fetch(req, env) {
  const headers = { "Access-Control-Allow-Origin": "https://dkvkvk.github.io",
    "Access-Control-Allow-Methods": "GET, PUT, OPTIONS",
    "Access-Control-Allow-Headers": "Authorization, Content-Type, If-Match",
    "Access-Control-Expose-Headers": "ETag", "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": "no-store" };
  const reply = (status, body = null) => new Response(body, { status, headers });
  if (req.method === "OPTIONS") return reply(204);
  if (!env.TOKEN || req.headers.get("Authorization") !== `Bearer ${env.TOKEN}`) return reply(401);
  const { value, metadata } = await env.SYNC.getWithMetadata("folio");
  if (metadata?.etag) headers.ETag = metadata.etag;
  if (req.method === "GET") return value === null ? reply(404) : reply(200, value);
  if (req.method !== "PUT") return reply(405);
  if (req.headers.get("If-Match") && req.headers.get("If-Match") !== headers.ETag) return reply(412);
  const bytes = await req.arrayBuffer();
  if (bytes.byteLength > 9 * 1024 * 1024) return reply(413);
  const format = JSON.parse(new TextDecoder().decode(bytes))?.format;
  if (!["verba-folio-sync-1", "verba-folio-encrypted-1"].includes(format)) return reply(400);
  headers.ETag = `"${crypto.randomUUID()}"`;
  await env.SYNC.put("folio", bytes, { metadata: { etag: headers.ETag } });
  return reply(204);
} };
```

</details>

<details>
<summary><strong>站长部署：Cloudflare R2 音频加速与离线素材包</strong></summary>

- 网页版与 Android 默认开箱即播；站长如需全站国内满速音频，可在仓库 Secrets 配置 `AUDIO_PUBLIC_BASE_URL`（及可选的 `R2_ENDPOINT` / `R2_BUCKET` / `R2_ACCESS_KEY_ID` / `R2_SECRET_ACCESS_KEY`），详见 [R2 加速配置计划](docs/web-direct-assets-and-r2-plan.md)。
- 离线手工素材包备份：[题库 ZIP（28 MiB）](https://github.com/dkvkvk/verba-folio/releases/download/cet-content-v1.5.0/cet-question-bank-v1.5.0.zip) · [听力 ZIP（743 MiB）](https://github.com/dkvkvk/verba-folio/releases/download/cet-content-v1.5.0/cet-listening-v1.5.0.zip)。

</details>

---

## 构建与自动化流水线

- **Web PWA**：[.github/workflows/pages.yml](.github/workflows/pages.yml)（81 项单测 + Playwright 桌面/移动端 E2E + 自动部署 GitHub Pages）
- **Windows x64**：[.github/workflows/qt-desktop.yml](.github/workflows/qt-desktop.yml)（PyInstaller + Inno Setup 打包 + 真机实装启动验收）
- **Android 原生**：[.github/workflows/android-native.yml](.github/workflows/android-native.yml)（JVM/Compose 回归测试 + Android Lint + 正式证书签名与校验）

## 来源与致谢

- 题库与听力素材来自 [CET Practice v1.5.0](https://github.com/o-Sakurajimamai-o/cet-practice)，原始权利归相应权利人，详见 [素材权利说明](LICENSE-NOTICE.md)。
- 随机篇目与移动端练习交互参考了 [英语刷题机 Android](https://github.com/wssfk12138/android-english-multiple-choice-practice-machine)。
- 第三方依赖许可证见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

---

<sub>属于 <b>素笺工坊 · Folio Suite</b> 离线优先工具系列 · 同系列：<a href="https://github.com/dkvkvk/clear-ledger">素账 ClearLedger</a> · <a href="https://github.com/dkvkvk/paper-folio">研笺 PaperFolio</a> · <a href="https://github.com/dkvkvk/quiet-desk">静案 QuietDesk</a> · <a href="https://github.com/dkvkvk/prompt-forge">码坊 PromptForge</a></sub>
