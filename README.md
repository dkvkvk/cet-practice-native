# 英语研习室 · CET Practice

面向 Windows x64 的原生英语备考软件。支持四级、六级和考研真题，包含听力专项、错题复盘和离线词卡。题库和听力按需下载，下载后可离线练习。

**[下载 Windows x64 安装版](https://github.com/dkvkvk/cet-practice-native/releases/latest)** · **[打开在线网页版](https://dkvkvk.github.io/cet-practice-native/)**

## 安装与首次使用

1. 在 Releases 的 **Assets** 中下载 `CET-Practice-Setup-…-win-x64.exe`，双击安装。程序自带运行组件，无需另外安装 Python 或登录 GitHub。[最新发布](https://github.com/dkvkvk/cet-practice-native/releases/latest)
2. 从开始菜单打开「英语研习室」。第一次启动会弹出「使用指引」，带你选择考试、准备题库并认识各个功能，可随时跳过；之后可在「书斋设置 → 关于与更新 → 使用指引」再次打开。背单词可以直接开始。要练真题，在「试卷库」点「下载题库」，首次约下载 23 MiB。
3. 在右上角切换考试类别，可按年份、卷别和进度筛选。听力在第一次播放时按套下载并缓存。

| 考试 | 题库覆盖 |
| --- | --- |
| 大学英语四级 | 46 套，最新收录 2026 年 6 月 |
| 大学英语六级 | 76 套，最新收录 2026 年 6 月 |
| 考研英语 | 46 套，涵盖英语一、英语二和早年统考 |

## 练习与复盘

| 入口 | 用法 |
| --- | --- |
| 今日复习 | 选择 10 或 20 分钟，首页根据到期词卡、待复盘错题和未完成听力提示下一步，也可直接进入任一项目。 |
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

记录、词卡和缓存保存在 `%LOCALAPPDATA%\CETPracticeQt`，覆盖安装后可以继续使用。在「设置与备份」可导出学习记录和单词本，或导入兼容的旧版记录。

## 开发与发布

界面使用 PySide6 Widgets，题库和学习记录保存在 SQLite。GitHub Actions 在 Windows 上用 PyInstaller 打包，再用 Inno Setup 生成安装程序，并实装验证。安装包与 SHA-256 校验文件一起发布。[查看构建流程](.github/workflows/qt-desktop.yml) · [查看桌面版源码](qt_desktop/)

## 来源与致谢

- 题库与听力来自 CET Practice 原项目 v1.5.0。原项目也提供 Windows 和 macOS 便携版。真题及录音的原始权利归相应权利人。[原项目](https://github.com/o-Sakurajimamai-o/cet-practice) · [素材权利说明](LICENSE-NOTICE.md)
- 随机篇目和练习选项参考了英语刷题机的公开功能说明。[英语刷题机 Android](https://github.com/wssfk12138/android-english-multiple-choice-practice-machine)
- 依赖许可证与鸣谢随安装包提供。[第三方依赖说明](THIRD_PARTY_NOTICES.md)
