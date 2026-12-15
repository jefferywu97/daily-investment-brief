# 每日投资信息简报 · GitHub 自动版

无需云服务器或电脑常开。GitHub Actions 每个工作日北京时间 13:30 自动抓取数据、生成 HTML/JSON 简报、更新手机面板并发布到 GitHub Pages。

## 内容与隐私

- 9 只跟踪标的的公告/财报、机构研报、油金铜气行情、东方财富 7×24 要闻；公告/研报/要闻自动抽取重点摘要，统一转换为简体中文，摘要保留完整句子、不截断关键数字。
- 中证煤炭指数（399998）与秦皇岛Q5500动力煤现货基准；煤价为公开快讯摘要，非实时行情，页面标注报价日期与来源。
- 白底黑白灰移动端页面，自动保留最近 5 份简报。
- **不包含实盘持仓、成本、交易信号、网格参数和本地缓存。**
- 请把本目录作为独立仓库上传到 **GitHub 公开仓库**。GitHub Pages 免费方案不能用于私有仓库的免登录访问；不要把持仓文件加入这个仓库。

## 首次部署

1. 在 GitHub 新建一个公开仓库，例如 `daily-investment-brief`。
2. 只上传本目录中的文件，包含隐藏目录 `.github`：
   - `gen_daily_brief.py`
   - `gen_github_panel.py`
   - `requirements.txt`
   - `.gitignore`
   - `.github/workflows/daily-brief.yml`
3. 打开仓库 **Settings → Pages**，在 **Build and deployment** 中将 **Source** 设为 **GitHub Actions**。
4. 打开 **Actions**，选择 **Daily investment brief → Run workflow**，手动执行一次。
5. 运行成功后，页面地址显示在 Actions 的部署记录及仓库 **Settings → Pages** 中，形如 `https://你的用户名.github.io/daily-investment-brief/`。

## 更新已有仓库（简体中文与完整摘要版本）

1. 打开已有仓库，选择 **Add file → Upload files**。
2. 上传 `gen_daily_brief.py`、`gen_github_panel.py`、`zh_simplify.py` 和 `requirements.txt`，覆盖同名文件。
3. 同时更新 `.github/workflows/daily-brief.yml`，确保启用“历史归档写回仓库”步骤。
4. 点击 **Commit changes**；在 **Actions → Daily investment brief** 手动运行一次，或等待下一个工作日 13:30 自动运行。

## 手机/iPad 使用

用 Safari 打开页面地址，点击“分享 → 添加到主屏幕”。之后点击图标即可查看最新简报，无需电脑开机。

## 运行规则

- 定时：周一至周五 13:30（北京时间），对应 UTC 05:30。
- GitHub 定时任务可能延迟数分钟至更久，不保证严格准点。
- 单个数据源失败不会中断整体生成，页面会显示数据警告。
- 公开仓库连续 60 天无活动可能使定时工作流停用，届时手动运行一次即可恢复。
- 历史简报直接保存到仓库 `site/reports/`，保留最近 5 份，不依赖容易被清理的 Actions 缓存。
- 如数据源接口变更，需同步修改 `gen_daily_brief.py`。

## 本地测试

```bash
python3 -m pip install opencc-python-reimplemented
python3 gen_daily_brief.py --force
python3 gen_github_panel.py
python3 -m http.server 8000 --directory site
```

然后访问 `http://localhost:8000`。

## 与现有 WorkBuddy 面板的关系

这是独立的“信息简报版”，不替换现有网格交易面板。现有面板含实盘持仓和交易信号，继续保留在 WorkBuddy 云端；本版本用于电脑关闭时自动更新公开信息简报。
