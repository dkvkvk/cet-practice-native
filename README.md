# 素笺研习 · Verba Folio

面向 Windows x64 的原生英语备考软件。支持四级、六级和考研真题，包含听力专项、错题复盘和离线词卡。题库和听力按需下载，下载后可离线练习。

**[下载 Windows x64 安装版](https://github.com/dkvkvk/cet-practice-native/releases/latest)** · **[打开在线网页版](https://dkvkvk.github.io/cet-practice-native/)**

## 安装与首次使用

1. 在 Releases 的 **Assets** 中下载 `CET-Practice-Setup-…-win-x64.exe`，双击安装。程序自带运行组件，无需另外安装 Python 或登录 GitHub。[最新发布](https://github.com/dkvkvk/cet-practice-native/releases/latest)
2. 从开始菜单打开「素笺研习」。第一次启动会弹出「使用指引」，带你选择考试、准备题库并认识各个功能，可随时跳过；之后可在「书斋设置 → 关于与更新 → 使用指引」再次打开。背单词可以直接开始。要练真题，在「试卷库」点「下载题库」，首次约下载 23 MiB。
3. 在右上角切换考试类别，可按年份、卷别和进度筛选。听力在第一次播放时按套下载并缓存。

| 考试 | 题库覆盖 |
| --- | --- |
| 大学英语四级 | 46 套，最新收录 2026 年 6 月 |
| 大学英语六级 | 76 套，最新收录 2026 年 6 月 |
| 考研英语 | 46 套，涵盖英语一、英语二和早年统考 |

## v3.0.0

- 双端「今日日课」支持同步考试目标与日期，按真实学习进度生成三步清单。「学情析微」汇总词库、错题、近期正确率和写译篇数。
- `Ctrl+K`（macOS 浏览器用 `⌘K`）可检索栏目、试卷、词条和快捷动作。专注白噪音有细雨、暖噪、微风、自习四种实时合成预设，点击后播放。
- AI 助教支持六种任务，Web 支持流式答复与按卷会话。写译工坊可自查、对照参考、归档及跨端同步。Web 研习案台划词可从生词本和已缓存词书查释义，并用系统离线语音试听。

## 练习与复盘

| 入口 | 用法 |
| --- | --- |
| 今日日课 | 设置目标考试和日期，按到期词卡、待攻克错题或错词和当天实战进度查看三步清单。桌面端仍可安排 10 或 20 分钟的复习，并续听未完成的音频。 |
| 试卷库 | 选择整卷练习、随机完整篇目或限时模考。模考可设置分区倒计时，到时锁定分区并自动切换，最后一段到时后自动交卷。模考复盘提供客观题参考分、分区用时和写作翻译自评。 |
| 听力专项 | 整套练习支持倍速、篇目跳转和离线播放。「精听与听写」可设置 A–B 循环，边听边写并展开原文核对。 |
| 复习空间 | 查看客观题判分、练习历史、错题、收藏和标记。可按错误次数排序，集中重做薄弱题。 |
| 拾词温故 | 用离线闪卡做间隔复习，或从精选词库直接拼写和默写。真题划词可保存原句，复习时可查看来源。 |
| 薄弱项报告 | 查看近 7 或 30 天的题型正确率、重复错题与模考平均用时，从薄弱题型继续练习。 |

题目支持文字标记、收藏和笔记。已有原卷 PDF 可在设置中指定目录，再从题内用系统阅读器打开。客观题结果用于练习复盘，考研部分整卷另有客观题参考分。[桌面版使用说明](qt_desktop/README.md)

### 词库、拼写与默写

- 在桌面版或网页版打开「拾词温故 → 精选词库」，选择词书后按需下载。每章 20 词，最后一章包含剩余词条。也可导入本地 JSON，或把单个词、整章加入生词本。使用自定义镜像时请选择同一版本的词书，以便两端保持章节顺序。
- 「拼写练习」显示完整字母，「默写模式」可以隐藏全部字母、元音、辅音或随机一半。按住 Tab 或悬停可临时查看原词。`Ctrl+V` 切换拼写和默写，`Ctrl+J` 重播发音。
- 两端可切换美音和英音、配置自动朗读与提示音。优先播放有道发音，失败时改用系统语音。结算显示按键正确率、用时和 WPM，并可重练本章错词。个人生词本拼写会更新间隔复习计划。
- 使用原有「双向同步」接力生词本、章节、错词和每日拼写统计。本地词书可在另一端导入同一份 JSON，继续使用已同步的进度。在线词书在另一端首次打开时按需下载。

## 导入与连接

| 功能 | 如何使用 |
| --- | --- |
| ESQ 题库 | 在「设置与备份」选择「导入 ESQ 题库」。预览试卷和题量后确认导入，右上角选择「我的 ESQ 题库」即可练习。支持 ESQ 1.0/1.1 的客观题、图片和听力，可在只安装程序的情况下先导入自己的题库。 |
| AI 学习助手 | 在主界面侧栏打开，顶部选择辅导方式或配置模型，下方写问题并查看对话。题目和词卡可以带入可编辑的上下文，支持流式显示、停止和复制回复。 |
| AI 复习教练 | 从「今日复习」或「薄弱项报告」打开。勾选后可预览错题与到期词卡汇总，教练按需要读取数据并生成复习安排。 |
| 局域网同步 | 两台 Windows 电脑使用同一网络。在「书斋设置 → 备份与同步 → 局域网同步」生成配对码，另一端粘贴后交换记录，两端各自确认合并。弹窗内附操作步骤与「局域网同步帮助」。涉及 ESQ 练习时，两台电脑先导入同一份题库。 |
| 云端互通与网页版 | 桌面版在「书斋设置 → 备份与同步 → GitHub 云端同步」，网页版在「[云端互通](https://dkvkvk.github.io/cet-practice-native/?page=sync)」页面操作。可用 [创建 Gist Token (推荐)](https://github.com/settings/tokens/new?scopes=gist&description=Verba%20Folio%20Sync) 或 [创建私有仓库 Token](https://github.com/settings/tokens/new?scopes=repo&description=Verba%20Folio%20Sync) 生成令牌（[管理已有 Token](https://github.com/settings/tokens) / [新建私有仓库](https://github.com/new)），也可不登录直接导出/导入 JSON。两处均内置一键跳转链接、3 步教程与「数据互传帮助」。 |
| 软件更新 | 在「设置与备份」点「检查更新」，下载后程序校验文件大小和 SHA-256。确认后打开 Windows 安装程序进行覆盖安装。 |

## 弱网与离线素材

下载中断时，程序会在当次任务中续传。主素材源不可用时，自动尝试原作者的同版本发布包，文件通过 SHA-256 校验后才会进入缓存。两个线上来源都托管在 GitHub。[原作者备用源](https://github.com/o-Sakurajimamai-o/cet-practice/releases/tag/v1.5.0)

可以提前保存以下 ZIP。断网时打开「设置与备份 → 选择本地素材包」，直接选择 ZIP 并保留文件原位置。也可选择原作者同版本的 Windows `NoAudio` 或 `WithAudio` ZIP。

| 离线文件 | 大小 | 内容 |
| --- | --- | --- |
| [题库 ZIP](https://github.com/dkvkvk/cet-practice-native/releases/download/cet-content-v1.5.0/cet-question-bank-v1.5.0.zip) | 约 28 MiB | 四六级和考研题库、题图 |
| [听力 ZIP](https://github.com/dkvkvk/cet-practice-native/releases/download/cet-content-v1.5.0/cet-listening-v1.5.0.zip) | 约 743 MiB | 76 套听力录音，可选 |

## 数据与备份

本地学习档案可在「云端互通」（Web）或「书斋设置 → 备份与同步」（Windows）导出为 `verba-folio-backup-YYYY-MM-DD.json`，也可在两端合并导入。档案包含词卡、练习和同步设置。自定义试卷沿用原始 JSON，可在另一设备导入同一原文件。桌面端导入真题练习记录前需打开对应题库。

- 生词本和错词集中营可导出 Anki TSV 或 Markdown 速记单。TSV 首行为字段名，词义里的换行和制表符折叠为空格。导入 Anki 时请将首行用作列名，并映射六列。
- 在 Web 研习案台划选原文、题干或听力原文，可编辑释义后连同原句收入生词本。「模拟计时」支持暂停和交卷，从复盘中可直接重练错题。
- 「错题拾遗」可按类型、试卷或关键词筛选。重答后可标记为已掌握，也可恢复。明暗模式会跨端同步，选择「跟随系统」时由各设备决定明暗。
- 「学情析微」的达标率以选定期间的全部日期为分母。当天尚未达标时，当前连续达标天数可以从昨天算起。

记录、词卡和缓存保存在 `%LOCALAPPDATA%\CETPracticeQt`，覆盖安装后可以继续使用。

### 自定义试卷 JSON

在网页版「研习案台」或桌面版「真题文库」选择「导入试卷 JSON」。UTF-8 文件上限为 4 MiB，试卷包含 1–200 道单选题，可选填篇目、听力原文及 HTTPS 音频地址。同一试卷在各设备使用相同的 `id`，以便关联词卡来源和作答记录。桌面版从「我的 ESQ 题库」打开已导入试卷。 [JSON Schema](web/paper.schema.json)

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

## 开发与发布

界面使用 PySide6 Widgets，题库和学习记录保存在 SQLite。GitHub Actions 在 Windows 上用 PyInstaller 打包，再用 Inno Setup 生成安装程序，并实装验证。安装包与 SHA-256 校验文件一起发布。[查看构建流程](.github/workflows/qt-desktop.yml) · [查看桌面版源码](qt_desktop/)

## 来源与致谢

- 题库与听力来自 CET Practice 原项目 v1.5.0。原项目也提供 Windows 和 macOS 便携版。真题及录音的原始权利归相应权利人。[原项目](https://github.com/o-Sakurajimamai-o/cet-practice) · [素材权利说明](LICENSE-NOTICE.md)
- 随机篇目和练习选项参考了英语刷题机的公开功能说明。[英语刷题机 Android](https://github.com/wssfk12138/android-english-multiple-choice-practice-machine)
- 依赖许可证与鸣谢随安装包提供。[第三方依赖说明](THIRD_PARTY_NOTICES.md)
