# 英语研习室 · CET Practice 桌面版

在 [GitHub Releases](https://github.com/dkvkvk/cet-practice-native/releases/latest) 下载 Windows x64 安装程序，双击安装后从开始菜单打开「英语研习室」。

## 学习流程

- 试卷库支持英语四级、六级和考研英语。可按年份、卷别、练习进度或关键字找真题。
- 首次做题点「下载题库」。应用从 [GitHub 素材发布页](https://github.com/dkvkvk/cet-practice-native/releases/tag/cet-content-v1.5.0) 下载数据库和题库报告，约 23 MiB，无需登录 GitHub。
- 整卷和听力专项可保存续做。听力在首次播放时下载当套录音，可调倍速、音量和跳到篇目。题库和录音缓存后可离线使用。
- 「随机篇目」从当前筛选的试卷抽取一篇完整阅读、完形／选词填空或新题型／段落匹配。未交卷可继续，也可另抽一篇。
- 普通四选一可以在答题前打乱选项，交卷后按原卷标号对照解析。计时可以暂停，保存的练习会记住计时和选项状态。交卷前可以跳到第一道未答客观题。
- 试卷内有原文、参考译文、解析与句子精讲。可标注、收藏、写笔记，也能手动纠正题干或参考答案。
- 复习空间提供答题历史、按题型重做错题、收藏与标记导出。错题可按错误次数排序。学习记录与词卡可以一起备份，也支持旧版学习记录 JSON。

- 词卡可直接使用。支持添加和管理词汇、导入 TXT、TSV、CSV 和兼容 JSON、使用 Windows 已安装的英文语音朗读。

## 每日与限时练习

- 打开「今日复习」选择约 10 或 20 分钟的计划，按提示处理到期词卡、易错题和未完成的听力。
- 听力题内点「精听与听写」。移动播放进度，在目标段落分别设置 A 点、B 点，勾选循环。听写草稿自动保存在本机。展开原文后可划词，并保存原句及当前录音位置。
- 在试卷库选择「限时模考」，按本套题实际分区设置分钟数。退出时保存练习用时，重新打开可继续。交卷后打开「模考复盘」，查看客观题参考分、分区用时并保存写作或翻译自评。
- 「薄弱项报告」支持近 7 天及近 30 天。正确率的分母包含漏答的可判分题，分区平均用时来自已交卷的模考。可从最薄弱的题型重做错题或抽取材料。

篇目练习和复盘功能参考了英语刷题机的公开功能说明。[英语刷题机 Android](https://github.com/wssfk12138/android-english-multiple-choice-practice-machine)

手动选择的原卷 PDF 可在系统 PDF 阅读器打开。考研题图按需从同一仓库下载。听力和真题来自原作者 v1.5.0，原始权利归相应权利人。

## ESQ、AI 与局域网

- 在「设置与备份 → 导入 ESQ 题库」选择带答案的 ESQ 1.0/1.1 包，预览并确认后即可在「我的 ESQ 题库」练习。相同试卷跳过导入，已有记录继续使用。单包适用 100 MiB 上限。
- 「AI 学习助手」可配置 OpenAI 兼容的聊天接口。使用本机 Ollama 时可填写 `http://localhost:11434/v1`，模型名使用本机实际安装的名称。对话保存在本机，Key 由当前 Windows 用户的凭据保护。发送时会把输入和近期对话交给所选服务。
- 两台 CET Practice Windows 版电脑连接同一局域网，一台生成配对码，另一台粘贴并交换，两端确认后合并记录。配对码单次有效，五分钟后过期。使用本机专用网络，相关题库先在两台电脑准备好。
- 「检查更新」从本项目 GitHub Releases 查询正式版。下载的安装包经 SHA-256 校验后，由用户确认运行。

## 连接不稳时获取素材

- 下载中断时会在当次任务中重试剩余部分。主素材源不可用时会尝试 [原作者的 v1.5.0 发布](https://github.com/o-Sakurajimamai-o/cet-practice/releases/tag/v1.5.0)。每个素材都会校验 SHA-256 后再保存。
- 可以预先从 [本站的素材发布](https://github.com/dkvkvk/cet-practice-native/releases/tag/cet-content-v1.5.0) 保存 `cet-question-bank-v1.5.0.zip` 和可选的 `cet-listening-v1.5.0.zip`，也可使用原作者同版本的 Windows `NoAudio` 或 `WithAudio` ZIP。
- 在试卷库或「设置与备份」点「选择本地素材包」，直接选择 ZIP。可以分别选择题库和听力包。保留 ZIP 在原位置，程序会离线读取需要的资料并缓存。

## 存储和构建

学习记录和下载资料默认在 %LOCALAPPDATA%\CETPracticeQt。覆盖安装可继续使用已有题库、听力缓存及学习记录。Windows 安装程序可卸载应用，用户数据目录独立。

GitHub Actions 在 Windows x64 上运行 PySide6 验收、PyInstaller 和 Inno Setup，构建完成后上传安装包和校验文件。

首页插图由 Codex 内置 imagegen 生成，素材见 assets/study-hero.png，生成提示见 assets/artwork-prompt.md。
