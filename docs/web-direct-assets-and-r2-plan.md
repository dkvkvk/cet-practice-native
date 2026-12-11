# 素笺研习 · Verba Folio 网页版「素材开箱即用」与 Cloudflare R2 加速实施计划

> 适用仓库：`dkvkvk/verba-folio`（本地：`d:\Code\cet-practice-native`）  
> 目标：让普通用户打开网页版（https://dkvkvk.github.io/verba-folio/）无需手动下载 743 MiB 压缩包、无需配置任何镜像或密钥，点开试卷即可直接做题、看题图、背词与在线精听。

---

## 一、核心产品原则

1. **普通用户零配置**：听力主面板只保留播放器、倍速、快退/快进、A-B 复读、逐句听写与一键「离线缓存本套」；隐藏极客路径、ZIP 外链与节点配置细节。
2. **后台静默多源容灾**：按优先级自动尝试「站长默认高速源（R2/自定义 CDN）→ 同源静态路径 → 内置国内加速镜像 → GitHub Releases 直链」，超时（6–8s）自动切源并记住最快可用源。
3. **优雅降级**：仅在全部在线源均不可达或断网时，浮现轻量重试与「从本地选择音频」兜底；高级设置统一收纳在「设置 → 高级设置」折叠区。
4. **站长一次性自动化**：配置一次 GitHub Secrets 后，由 GitHub Actions 自动拆包上传并注入全局默认高速地址，无需修改业务代码。

---

## 二、技术改造范围（由 Codex 在独立分支实现）

| 模块 | 改造内容 | 关键文件 |
| :--- | :--- | :--- |
| **听力拆包与清单** | 从 `cet-content-v1.5.0` 解压全部 76 套 `.m4a`，按规范 ASCII 命名上传至独立 Release `cet-listening-tracks-v1.5.0`（可选同步上传 R2），生成映射清单 | `scripts/publish-listening-tracks.py`、`.github/workflows/publish-listening-tracks.yml`、`web/listening-manifest.json` |
| **听力直连播放与缓存** | 自动匹配清单在线流式播放（支持 Range 拖动），超时自动切源并记忆最快节点；支持 CORS 源一键写入 `CacheStorage` 离线精听 | `web/listening.js`、`web/sw.js` |
| **完整题库与题图按需直载** | Pages 构建阶段自动拆包 `cet-question-bank-v1.5.0.zip` 为 `papers-index.json` + 按套 `papers/<id>.json` + 同源题图，点击即载并自动本地缓存；本地无构建产物时平滑降级回示例卷 | `scripts/build-web-content.py`、`.github/workflows/pages.yml`、`web/app.js` |
| **词书在线直拉与缓存** | 12 本词书一键在线加载（含进度与多镜像回退）并自动持久化到 IndexedDB / CacheStorage | `web/dicts-store.js` |
| **日期控件瑕疵修复** | 修复 `<input type="date">` 在中文环境下出现 `日/mm/yyyy` 中英混杂占位的问题，保证浅色/深色/移动端观感统一 | `web/` 相关日期表单与样式 |
| **回归测试与视觉验收** | 补齐候选源排序、自定义基址安全校验、超时切源、按套加载与日期交互测试，跑通全量单测与 Playwright 浏览器验收 | `scripts/check-vocab-web.cjs`、`scripts/check-vocab-browser.cjs`、`scripts/check-responsive-browser.cjs` |

---

## 三、Cloudflare R2 免费托管配置手册（站长一次性操作）

> 76 套 `.m4a` 总计约 **0.74 GB**，远低于 Cloudflare R2 免费额度（**10 GB 存储 / 月 + 0 流量费 + 1,000 万次 Class B 读取 / 月**；开通 R2 需绑卡或 PayPal 验证，不超额不扣费）。

### 第 1 步：创建 Bucket
1. 登录 [Cloudflare Dashboard](https://dash.cloudflare.com/) → **R2 Object Storage** → **Create bucket**。
2. Bucket 名称填写 `verba-folio-audio`，Location 选择 **Asia-Pacific (APAC)**，创建。

### 第 2 步：开启公开访问并配置 CORS
进入 `verba-folio-audio` → **Settings**：
1. **公开访问（二选一）**：
   - 快捷测试：开启 **Public Development URL**，获得 `https://pub-xxxxxxxx.r2.dev`。
   - 正式推荐：在 **Custom Domains** 绑定自己的子域名（如 `audio.yourdomain.com`），不限速且自动走 Cloudflare 边缘缓存。
2. **CORS Policy** → **Add CORS policy**，粘贴并保存（用于支持网页端「一键缓存离线听」与 Range 拖拽）：
   ```json
   [
     {
       "AllowedOrigins": [
         "https://dkvkvk.github.io",
         "http://localhost:8000",
         "http://127.0.0.1:8000"
       ],
       "AllowedMethods": ["GET", "HEAD"],
       "AllowedHeaders": ["Range", "Content-Type"],
       "ExposeHeaders": ["Content-Length", "Content-Range", "Accept-Ranges"],
       "MaxAgeSeconds": 86400
     }
   ]
   ```

### 第 3 步：创建最小权限 R2 API Token
1. R2 首页右侧点击 **Manage R2 API Tokens** → **Create API token**。
2. 配置项：
   - **Token name**：`verba-folio-github-actions`
   - **Permissions**：**Object Read & Write**（不要给 Admin 权限）
   - **Specify bucket(s)**：**Apply to specific buckets only** → 仅勾选 `verba-folio-audio`
   - **TTL**：`Forever`（或按需设定）
3. 点击 **Create API Token**，在结果页立刻复制密钥（`Secret Access Key` 仅展示一次）。

---

## 四、GitHub Actions Secrets 填写清单

填写入口：https://github.com/dkvkvk/verba-folio/settings/secrets/actions → **New repository secret**

| Secret 名称（严格区分大小写） | 值示例 | 获取位置 |
| :--- | :--- | :--- |
| `R2_BUCKET` | `verba-folio-audio` | R2 存储桶名称 |
| `R2_ENDPOINT` | `https://<AccountID>.r2.cloudflarestorage.com` | R2 首页 **Account Details → Account ID** 拼接，或 Token 生成页的 **S3 API Endpoint** |
| `R2_ACCESS_KEY_ID` | 32 位字符串 | R2 API Token 生成页 **Access Key ID** |
| `R2_SECRET_ACCESS_KEY` | 64 位字符串 | R2 API Token 生成页 **Secret Access Key** |
| `AUDIO_PUBLIC_BASE_URL` | `https://audio.yourdomain.com`（末尾不加 `/`） | Bucket **Settings → Custom Domains** 或 **Public Development URL** |

---

## 五、上线操作清单（Checklist）

- [ ] 审核并合入 Codex 提交的 `feat/web-direct-assets` 分支至 `main`
- [ ] （可选）按第三、四节完成 Cloudflare R2 配置与 5 个 GitHub Secrets 填写
- [ ] 在 https://github.com/dkvkvk/verba-folio/actions 手动运行一次 **`publish-listening-tracks`** 工作流（拆包 76 套 `.m4a` 并同步至 Release / R2）
- [ ] 确认 **`Deploy Verba Folio Web Edition`** 工作流运行全绿
- [ ] 打开 https://dkvkvk.github.io/verba-folio/ 实测：
  - [ ] 任意年份真题点开即可直接作答、题图正常加载
  - [ ] 听力精听直接显示总时长并流畅播放/拖拽/倍速/A-B 复读
  - [ ] 点击「离线缓存本套」后断网仍可播放
  - [ ] 日期选择器不再出现 `日/mm/yyyy`
