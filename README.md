<p align="center"><img src="web/app-icon-192.png" width="76" alt="素笺研习 · Verba Folio 图标"></p>
<h1 align="center">素笺研习 · Verba Folio</h1>
<p align="center"><strong>离线优先的四六级 / 考研英语精读备考台 · Windows 原生桌面 + PWA 网页双端与端到端加密同步。</strong></p>
<p align="center">
  <a href="https://dkvkvk.github.io/verba-folio/"><strong>打开在线网页版 ↗</strong></a>
  · <a href="https://github.com/dkvkvk/verba-folio/releases/latest"><strong>下载 Windows x64 安装版</strong></a>
  · <a href="#界面预览">界面预览</a>
  · <a href="qt_desktop/README.md">桌面版使用说明</a>
</p>

支持大学英语四级、六级与考研英语真题，集精读标注、听力 A–B 复读与逐句听写、错题复盘、离线间隔复习词卡、AI 研习助教与五通道 E2EE 云端同步于一体。题库与听力按需下载，下载后全程可离线练习。

![素笺研习案台：听力精听、期刊排版原文与即时判分](docs/screenshots/workbench-light.png)

## 界面预览

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/today-light.png" alt="今日日课：考试倒计时、三步日课与打卡进度"><br>
      <sub><b>今日日课</b> · 目标考试倒计时、三步学习清单与连续专注统计</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/vocab-light.png" alt="拾词温故：离线闪卡、美英发音与间隔复习"><br>
      <sub><b>拾词温故</b> · 闪卡回忆、拼写/默写、选义速刷与美英双音朗读</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/analytics-light.png" alt="学情析微：记忆曲线四阶段分布与未来 7 天复习负荷"><br>
      <sub><b>学情析微（v3.5 新增）</b> · 记忆曲线四档分布与未来 7 天复习负荷预测</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/workbench-dark.png" alt="素笺研习墨砚暗色精读案台"><br>
      <sub><b>墨砚暗色模式</b> · 双端同步明暗外观与沉浸书斋（Ctrl+Shift+Z）</sub>
    </td>
  </tr>
</table>

## 安装与首次使用

1. **网页端即开即用**：打开 [在线网页版](https://dkvkvk.github.io/verba-folio/) 即可按套加载完整真题、在线精听和练习词书，也可安装为离线 PWA。
2. **Windows 原生桌面版**：在 Releases 的 **Assets** 中下载 `CET-Practice-Setup-…-win-x64.exe`，双击安装。程序自带运行组件，无需另外安装 Python 或登录 GitHub。[最新发布](https://github.com/dkvkvk/verba-folio/releases/latest)
3. 从开始菜单打开「素笺研习」。首次启动会弹出「使用指引」，带你选择考试、准备题库并认识各个功能（之后可在「书斋设置 → 关于与更新 → 使用指引」再次打开）。背单词可直接开始；练习完整真题只需在「试卷库」点「下载题库」（首次约 23 MiB），听力在第一次播放时按套下载并缓存。

| 考试 | 题库覆盖 |
| :--- | :--- |
| 大学英语四级 | 46 套，最新收录 2026 年 6 月 |
| 大学英语六级 | 76 套，最新收录 2026 年 6 月 |
| 考研英语 | 46 套，涵盖英语一、英语二和早年统考 |

## 近期更新（v3.5.x）

- **双端加密本地备份**：支持「加密导出本地备份 JSON」（沿用 `PBKDF2-SHA256 + AES-256-GCM` `verba-folio-encrypted-1` 信封）与自动识别解密导入，Web 与桌面端加密备份文件可直接互通。
- **记忆曲线与 7 天复习负荷**：「学情析微」新增新词 / 巩固中 / 熟悉 / 已掌握四档分布与未来 7 天预计到期词卡数，并支持一键进入到期词卡复习。
- **跨卷「精读摘抄本」**：Web 端「错题拾遗」新增跨卷摘抄本标签页，汇总全部荧光标注与随堂札记，支持按颜色、试卷与关键词筛选、一键复制佳句、直达原卷及跨卷导出 Markdown。

<details>
<summary><strong>查看历史版本更新（v3.0.0 – v3.4.0）</strong></summary>

### v3.4.0
- 研习案台新增「制作试卷」，可粘贴试卷文本识别题目和答案，编辑单选题与写译题后立即练习，或导出双端互通的 JSON。桌面版也可直接导入 UTF-8 TXT。
- 双端从本机生词本与已缓存词书联想形近词，可查看释义对比或交给 AI 助教辨析。
- 学情析微新增近 7 天和 30 天复盘，显示与上一周期的差值并支持导出 Markdown。周期易错字母自本版开始按日记录。
- 五条云同步通道均可启用端到端加密。在参与同步的设备上更新至本版并填写相同口令即可，口令只保存在本机。网页版须在 HTTPS 或本机安全页面使用加密同步。

### v3.3.0
- Web 研习案台的内置样卷提供逐句听写，可使用本地英语语音和词级核对，并把漏词或拼错词连同原句收进生词本。样卷原文是合成练习稿，使用原卷或自有音频时可手动设 A–B 区间。
- 双端云端互通支持先预览新增与更新，再确认合并。可在当前设备开启自动静默同步。
- 生词本支持自定义标签、专项练习、批量打标、删除和 Anki TSV 导出。大词库搜索分页显示。批量删除作用于本机，后续合并可恢复云端已有的词卡。

### v3.2.0
- 双端支持五种云端存储通道，新增 WebDAV、Gitee 私有仓库和自定义 HTTP。未同步时可从侧栏或移动端顶栏一键同步。
- 在研习案台或拾词温故切换沉浸书斋。阅读字号有三档，随学习设置跨端同步。沉浸模式可用 `Ctrl+Shift+Z`（macOS 用 `⌘⇧Z`）或命令面板切换。
- Web 离线时显示本地可用状态，PWA 更新后可选择刷新。研习案台支持浏览器打印或导出 PDF，保留题目、解析与荧光标注。
- 拼写、听写、选义和闪卡结算后用 `Enter` 重练本轮错词或继续下一章。

### v3.1.0
- 番茄专注钟支持预设、自定义、暂停和跳过。自然完成的专注时长可同步，并可在结束时淡出环境音。
- 选义速刷支持看词和听音，闪卡速刷可翻面自评。答对或认识计入词汇目标，答错或忘记进入错词集中营。
- Web 研习案台支持三色划线和随堂札记，可导出 Markdown 精读笔记。标注、编辑及删除随双端云同步与 JSON 备份保留。

### v3.0.0
- 双端「今日日课」支持同步考试目标与日期，按真实学习进度生成三步清单。「学情析微」汇总词库、错题、近期正确率和写译篇数。
- `Ctrl+K`（macOS 浏览器用 `⌘K`）可检索栏目、试卷、词条和快捷动作。专注白噪音有细雨、暖噪、微风、自习四种实时合成预设，点击后播放。
- AI 助教支持六种任务，Web 支持流式答复与按卷会话。写译工坊可自查、对照参考、归档及跨端同步。Web 研习案台划词可从生词本和已缓存词书查释义，并用系统离线语音试听。

</details>

## 练习与复盘

| 入口 | 用法 |
| :--- | :--- |
| **今日日课** | 设置目标考试和日期，按到期词卡、待攻克错题或错词和当天实战进度查看三步清单。桌面端仍可安排 10 或 20 分钟的复习，并续听未完成的音频。 |
| **试卷库 / 研习案台** | 选择整卷练习、随机完整篇目或限时模考。模考可设置分区倒计时，到时锁定分区并自动切换，最后一段到时后自动交卷。模考复盘提供客观题参考分、分区用时和写作翻译自评。 |
| **听力专项** | 整套练习支持倍速、篇目跳转和离线播放。「精听与听写」可设置 A–B 循环，边听边写并展开原文核对。 |
| **复习空间 / 错题拾遗** | 查看客观题判分、练习历史、错题、收藏、三色荧光标注与精读摘抄本。可按错误次数排序，集中重做薄弱题。 |
| **拾词温故** | 用离线闪卡做间隔复习，或从精选词库直接拼写和默写。真题划词可保存原句，复习时可直达原题或录音位置。 |
| **学情析微 / 薄弱项报告** | 查看记忆曲线与未来 7 天复习负荷、近 7/30 天题型正确率、重复错题与模考平均用时，从薄弱项一键继续练习。 |

题目支持文字标记、收藏和笔记。已有原卷 PDF 可在设置中指定目录，再从题内用系统阅读器打开。客观题结果用于练习复盘，考研部分整卷另有客观题参考分。[桌面版使用说明](qt_desktop/README.md)

### 词库、拼写与默写

- 在桌面版或网页版打开「拾词温故 → 精选词库」，选择词书后按需下载。每章 20 词，最后一章包含剩余词条。也可导入本地 JSON，或把单个词、整章加入生词本。使用自定义镜像时请选择同一版本的词书，以便两端保持章节顺序。
- 「拼写练习」显示完整字母，「默写模式」可以隐藏全部字母、元音、辅音或随机一半。按住 `Tab` 或悬停可临时查看原词。`Ctrl+V` 切换拼写和默写，`Ctrl+J` 重播发音。
- 两端可切换美音和英音、配置自动朗读与提示音。优先播放有道发音，失败时改用系统语音。结算显示按键正确率、用时和 WPM，并可重练本章错词。个人生词本拼写会更新间隔复习计划。
- 使用「双向同步」接力生词本、章节、错词和每日拼写统计。本地词书可在另一端导入同一份 JSON，继续使用已同步的进度；在线词书在另一端首次打开时按需下载。

## 导入与连接

| 功能 | 如何使用 |
| :--- | :--- |
| **ESQ 题库** | 在「设置与备份」选择「导入 ESQ 题库」。预览试卷和题量后确认导入，右上角选择「我的 ESQ 题库」即可练习。支持 ESQ 1.0/1.1 的客观题、图片和听力，可在只安装程序的情况下先导入自己的题库。 |
| **AI 学习助手** | 在主界面侧栏打开，顶部选择辅导方式或配置模型，下方写问题并查看对话。题目和词卡可以带入可编辑的上下文，支持流式显示、停止和复制回复。 |
| **AI 复习教练** | 从「今日复习」或「薄弱项报告」打开。勾选后可预览错题与到期词卡汇总，教练按需要读取数据并生成复习安排。 |
| **局域网同步** | 两台 Windows 电脑使用同一网络。在「书斋设置 → 备份与同步 → 局域网同步」生成配对码，另一端粘贴后交换记录，两端各自确认合并。弹窗内附操作步骤与「局域网同步帮助」。 |
| **云端互通与网页版** | 桌面版在「书斋设置 → 备份与同步 → 云端同步」，网页版在「[云端互通](https://dkvkvk.github.io/verba-folio/?page=sync)」页面操作。可用 [创建 Gist Token（推荐）](https://github.com/settings/tokens/new?scopes=gist&description=Verba%20Folio%20Sync) 或 [创建私有仓库 Token](https://github.com/settings/tokens/new?scopes=repo&description=Verba%20Folio%20Sync) 生成令牌（[管理已有 Token](https://github.com/settings/tokens) / [新建私有仓库](https://github.com/new)），也可不登录直接导出/导入 JSON。 |
| **软件更新** | 在「设置与备份」点「检查更新」，下载后程序校验文件大小和 SHA-256。确认后打开 Windows 安装程序进行覆盖安装。 |

### 多通道云端互通（E2EE）

两端选择同一个存储目标，点击「双向同步」即可拉取、合并并回传 `verba-folio-sync.json`。侧栏出现「有未同步变更」时，可点击「立即同步」。凭据仅保存在设备上，Windows 使用 DPAPI 加密。填写可选「同步口令」后，上传内容使用 `AES-256-GCM` 加密；同步口令与通道令牌分别填写，口令不会写入备份 JSON。

| 通道 | 配置 |
| :--- | :--- |
| **GitHub 私密 Gist** | 填带 `gist` 权限的令牌。Gist ID 可留空，首次同步自动定位或创建文件。 |
| **GitHub 私有仓库** | 填带 `repo` 权限的令牌、`owner/repo` 和分支（默认 `main`）。 |
| **WebDAV** | 填 HTTPS 目录（建议以 `/` 结尾）或 JSON 文件 URL、用户名和应用密码。可修改默认文件名。 |
| **Gitee 私有仓库** | 先创建私有仓库并初始化分支，再填写私人令牌、`owner/repo`、分支（默认 `master`）和文件路径。 |
| **自定义 HTTP** | 填 HTTPS 端点，按需填 Bearer Token。GET 读取 JSON 或返回 404，PUT 接收 UTF-8 JSON。服务端可返回 ETag 并在 `If-Match` 过期时返回 412。 |

URL 不可内嵌凭据。本机测试可用 `http://localhost` 或 `http://127.0.0.1`。网页版需要服务端允许 Pages 来源，并开放 `GET, PUT, OPTIONS`（WebDAV 可加 `PROPFIND`）、允许 `Authorization, Content-Type, If-Match, Depth` 请求头，以及在使用 ETag 时暴露该响应头。Alist、Nextcloud 或反向代理可配置 CORS；也可以使用桌面版直连。

<details>
<summary><strong>展开查看 Cloudflare Worker + KV 自定义同步端示例</strong></summary>

绑定 `SYNC` 为一个 KV namespace，以 Worker secret 设置 `TOKEN`。示例为一个 HTTPS 端点保存一份档案。KV 最终一致，ETag 检查仅供设备交替同步时发现冲突；多客户端并发写入可改用具备原子条件更新的存储。

```js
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
  const match = req.headers.get("If-Match");
  if (match && match !== headers.ETag) return reply(412);
  const bytes = await req.arrayBuffer();
  if (bytes.byteLength > 9 * 1024 * 1024) return reply(413);
  try {
    const format = JSON.parse(new TextDecoder().decode(bytes))?.format;
    if (!["verba-folio-sync-1", "verba-folio-encrypted-1"].includes(format)) return reply(400);
  }
  catch { return reply(400); }
  headers.ETag = `"${crypto.randomUUID()}"`;
  await env.SYNC.put("folio", bytes, { metadata: { etag: headers.ETag } });
  return reply(204);
} };
```

</details>

## 弱网与离线素材

- **网页版**打开试卷即可播放，网络较慢时会自动换源。想断网听这一套，点「离线缓存本套」。
- 真题、题图和 12 本词书在打开或选择后按需读取并自动缓存。

<details>
<summary>仅部署站点时需要的音频设置</summary>

- 已有公开音频 CDN 时，只需在仓库 Actions Secrets 设置 `AUDIO_PUBLIC_BASE_URL`，如 `https://audio.example.com/`。Pages 构建会将这个公开地址写入听力清单，所有访客共用。
- 需要自动同步到 R2 时，再设置 `R2_ENDPOINT`、`R2_BUCKET`、`R2_ACCESS_KEY_ID`、`R2_SECRET_ACCESS_KEY`。分轨发布和 Pages 构建均可同步；文件已匹配时会直接跳过。R2 对象以清单中的文件名写入桶根目录。公开地址应映射到这些文件。
- 使用 R2 跨域离线缓存时，为站点域名启用 GET CORS。个人用户有特殊需要时，可在「书斋设置 → 高级设置」填写 HTTPS 目录或 `https://proxy.example.com/?url={url}` 模板，也可查看和清理缓存。 [Cloudflare R2 CORS 设置](https://developers.cloudflare.com/r2/buckets/cors/)

</details>

Windows 桌面版下载中断时会在当次任务中续传。主素材源不可用时，自动尝试原作者的同版本发布包，文件通过 SHA-256 校验后才会进入缓存。[原作者备用源](https://github.com/o-Sakurajimamai-o/cet-practice/releases/tag/v1.5.0)

可以提前保存以下 ZIP。断网时打开「设置与备份 → 选择本地素材包」，直接选择 ZIP 并保留文件原位置。也可选择原作者同版本的 Windows `NoAudio` 或 `WithAudio` ZIP。

| 离线文件 | 大小 | 内容 |
| :--- | :--- | :--- |
| [题库 ZIP](https://github.com/dkvkvk/verba-folio/releases/download/cet-content-v1.5.0/cet-question-bank-v1.5.0.zip) | 约 28 MiB | 四六级和考研题库、题图 |
| [听力 ZIP](https://github.com/dkvkvk/verba-folio/releases/download/cet-content-v1.5.0/cet-listening-v1.5.0.zip) | 约 743 MiB | 76 套听力录音，可选 |

## 数据与备份

本地学习档案可在「云端互通」（Web）或「书斋设置 → 备份与同步」（Windows）导出为明文或加密 `verba-folio-backup-YYYY-MM-DD.json`，也可在两端合并导入。记录、词卡和缓存保存在 `%LOCALAPPDATA%\CETPracticeQt`，覆盖安装后可以继续使用。

- 生词本和错词集中营可导出 Anki TSV 或 Markdown 速记单。TSV 首行为字段名，词义里的换行和制表符折叠为空格。导入 Anki 时请将首行用作列名，并映射六列。
- 在 Web 研习案台划选原文、题干或听力原文，可编辑释义后连同原句收入生词本。「模拟计时」支持暂停和交卷，从复盘中可直接重练错题。
- 「错题拾遗」可按类型、试卷或关键词筛选。重答后可标记为已掌握，也可恢复。明暗模式会跨端同步，选择「跟随系统」时由各设备决定明暗。
- 「学情析微」的达标率以选定期间的全部日期为分母。当天尚未达标时，当前连续达标天数可以从昨天算起。

<details>
<summary><strong>自定义试卷 JSON 格式示例（上限 4 MiB，附 Schema）</strong></summary>

在网页版「研习案台」选择「制作试卷」或「导入试卷 JSON」，桌面版「真题文库」可导入 JSON 或 UTF-8 TXT。文件上限为 4 MiB，试卷支持至多 200 道单选题、50 道写译题，可选填篇目、听力原文及 HTTPS 音频地址。同一试卷在各设备使用相同的 `id`，以便关联词卡来源和作答记录。桌面版从「我的 ESQ 题库」打开已导入试卷。[JSON Schema](web/paper.schema.json)

```json
{
  "id": "library-sample",
  "title": "图书馆阅读练习",
  "level": "cet6",
  "passages": ["The library stayed open late."],
  "questions": [
    {
      "stem": "When did the library close?",
      "options": ["Early", "Late"],
      "answer": "B",
      "explanation": "The passage says it stayed open late."
    }
  ]
}
```

</details>

## 开发与发布

界面使用 PySide6 Widgets，题库和学习记录保存在 SQLite；网页版为纯原生零依赖 PWA。GitHub Actions 在 Windows 上用 PyInstaller 打包，再用 Inno Setup 生成安装程序，并实装验证；安装包与 SHA-256 校验文件一起发布。[查看构建流程](.github/workflows/qt-desktop.yml) · [查看桌面版源码](qt_desktop/)

## 来源与致谢

- 题库与听力来自 CET Practice 原项目 v1.5.0。原项目也提供 Windows 和 macOS 便携版。真题及录音的原始权利归相应权利人。[原项目](https://github.com/o-Sakurajimamai-o/cet-practice) · [素材权利说明](LICENSE-NOTICE.md)
- 随机篇目和练习选项参考了英语刷题机的公开功能说明。[英语刷题机 Android](https://github.com/wssfk12138/android-english-multiple-choice-practice-machine)
- 依赖许可证与鸣谢随安装包提供。[第三方依赖说明](THIRD_PARTY_NOTICES.md)

---

<sub>属于 <b>素笺工坊 · Folio Suite</b> 离线优先工具系列 · 同系列：<a href="https://github.com/dkvkvk/clear-ledger">素账 ClearLedger</a> · <a href="https://github.com/dkvkvk/paper-folio">研笺 PaperFolio</a> · <a href="https://github.com/dkvkvk/quiet-desk">静案 QuietDesk</a> · <a href="https://github.com/dkvkvk/prompt-forge">码坊 PromptForge</a></sub>
