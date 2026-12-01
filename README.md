# 英语研习室 · CET Practice 桌面版

在私有仓库的 GitHub Actions 下载 CET-Practice-Windows-x64-Setup，解压下载的文件并双击 CET-Practice-Setup-2.0.0-win-x64.exe。安装后从开始菜单打开「英语研习室」。

## 学习流程

- 试卷库支持英语四级、六级和考研英语。可按年份、卷别、练习进度或关键字找真题。
- 首次做题点「下载题库」。应用从作者的公开发布包读取数据库和题库报告所需的片段，传输约 23 MiB。安装包已带 Python 和 Qt 功能组件。
- 整卷和听力专项可保存续做。听力在首次播放时下载当套录音，可调倍速、音量和跳到篇目。题库和录音缓存后可离线使用。
- 试卷内有原文、参考译文、解析与句子精讲。可标注、收藏、写笔记，也能手动纠正题干或参考答案。
- 复习空间提供答题历史、按题型重做错题、收藏与标记导出。学习记录与词卡可以一起备份，也支持旧版学习记录 JSON。
- 词卡可直接使用。支持添加和管理词汇、导入 TXT、TSV、CSV 和兼容 JSON、使用 Windows 已安装的英文语音朗读。

手动选择的原卷 PDF 可在系统 PDF 阅读器打开。考研题图按需从作者发布包读取。听力和真题的原始权利归相应权利人。

## 存储和构建

学习记录和下载资料默认在 %LOCALAPPDATA%\CETPracticeQt。Windows 安装程序可卸载应用，用户数据目录独立。

GitHub Actions 在 Windows x64 上运行 PySide6 验收、PyInstaller 和 Inno Setup，构建完成后上传安装包和校验文件。

首页插图由 Codex 内置 imagegen 生成，素材见 assets/study-hero.png，生成提示见 assets/artwork-prompt.md。
