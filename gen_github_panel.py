#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成不含实盘持仓的 GitHub Pages 简报面板。"""
import datetime
import glob
import html
import json
import os
import re
import shutil
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.join(BASE, "site")
REPORTS = os.path.join(SITE, "reports")
ARCHIVE = os.path.join(BASE, "brief_archive")

from gen_daily_brief import select_company_items, select_news, select_reports, compact_summary, render_coal_chart


def esc(value):
    return html.escape(str(value or ""))


def main():
    os.makedirs(REPORTS, exist_ok=True)
    os.makedirs(ARCHIVE, exist_ok=True)

    # 历史以仓库中的 site/reports 为准，不再依赖可能失效的 Actions 缓存。
    candidates = {}
    for folder in (BASE, REPORTS, ARCHIVE):
        for path in glob.glob(os.path.join(folder, "daily_brief_*.html")):
            candidates.setdefault(os.path.basename(path), path)
    files = [candidates[name] for name in sorted(candidates, reverse=True)]
    if not files:
        print("未找到信息简报，无法生成面板", file=sys.stderr)
        return 1

    for path in files:
        name = os.path.basename(path)
        target = os.path.join(REPORTS, name)
        if os.path.abspath(path) != os.path.abspath(target):
            shutil.copy2(path, target)
        json_path = path.replace(".html", ".json")
        json_target = os.path.join(REPORTS, name.replace(".html", ".json"))
        if os.path.exists(json_path) and os.path.abspath(json_path) != os.path.abspath(json_target):
            shutil.copy2(json_path, json_target)

    # 仅保留最近 5 份，避免仓库无限增长。
    report_names = sorted(
        (name for name in os.listdir(REPORTS) if re.fullmatch(r"daily_brief_\d{4}-\d{2}-\d{2}\.html", name)),
        reverse=True,
    )
    for name in report_names[5:]:
        for suffix in (".html", ".json"):
            old_path = os.path.join(REPORTS, name.replace(".html", suffix))
            if os.path.exists(old_path):
                os.remove(old_path)

    latest = os.path.join(REPORTS, report_names[0])
    latest_name = os.path.basename(latest)
    date = re.search(r"(\d{4}-\d{2}-\d{2})", latest_name).group(1)
    with open(latest.replace(".html", ".json"), encoding="utf-8") as handle:
        brief = json.load(handle)
    version = re.sub(r"\D", "", str(brief.get("generated", ""))) or date.replace("-", "")
    stocks = brief.get("stocks", [])
    reports = sum(len(stock.get("reports", [])) for stock in stocks)
    errors = list(brief.get("errors", []))
    for stock in stocks:
        errors.extend(stock.get("errors", []))
    for commodity in brief.get("commodities", []):
        if commodity.get("error"):
            errors.append("%s: %s" % (commodity["name"], commodity["error"]))
    archive = []
    for name in sorted(os.listdir(REPORTS), reverse=True):
        match = re.search(r"(\d{4}-\d{2}-\d{2})", name)
        if match and name.endswith(".html"):
            archive.append((match.group(1), name))

    links = "\n".join(
        '<a class="report" href="reports/%s?v=%s"><span>每日投资信息简报%s</span><span>%s</span></a>'
        % (esc(name), esc(version), '<b>最新</b>' if name == latest_name else '', esc(day))
        for day, name in archive
    )
    quote_cards = []
    for commodity in brief.get("commodities", []):
        if not commodity.get("price"):
            continue
        day = commodity.get("day", 0) or 0
        arrow = "▲" if day > 0 else ("▼" if day < 0 else "—")
        quote_cards.append(
            '<div class="quote"><span>%s</span><b>%s <small>%s</small></b>'
            '<span>%s %.2f%%%s</span></div>'
            % (
                esc(commodity.get("name")),
                esc(("%.3f" % commodity["price"]).rstrip("0").rstrip(".")),
                esc(commodity.get("unit")),
                arrow,
                abs(day),
                (" · " + esc(commodity.get("data_date"))) if commodity.get("data_date") else "",
            )
        )
    commodity_block = (
        '<h2>行情速览</h2><div class="quotes">%s</div>' % "".join(quote_cards)
        if quote_cards else ""
    )
    coal = brief.get("qinhuangdao_coal") or {}
    coal_block = ""
    if coal.get("price"):
        coal_block = (
            '<div class="coal"><div class="coal-row"><div><span>秦皇岛Q5500动力煤</span><b>%s <small>元/吨</small></b></div>'
            '<span>%s · <a href="%s" target="_blank">Mysteel</a></span></div>%s</div>'
            % (esc(("%.2f" % coal["price"]).rstrip("0").rstrip(".")), esc(coal.get("date")), esc(coal.get("url")),
               render_coal_chart(coal.get("history")))
        )
    warning = ""
    if errors:
        warning = '<p class="warning">部分数据源异常：%s</p>' % esc("；".join(errors))

    highlight_items = []
    for item in select_company_items(brief, 5):
        summary = item.get("summary", "")
        label = "%s · %s" % (item.get("stock", ""), item.get("kind", ""))
        title = esc(item.get("title", ""))
        if item.get("url"):
            title = '<a href="%s" target="_blank">%s</a>' % (esc(item["url"]), title)
        highlight_items.append('<div class="highlight"><span>%s</span><b>%s</b>%s</div>'
                               % (esc(label), title, ('<p>%s</p>' % esc(summary)) if summary else ''))
    for news in select_news(brief, 2):
        title = esc(news.get("title", ""))
        if news.get("url"):
            title = '<a href="%s" target="_blank">%s</a>' % (esc(news["url"]), title)
        summary = compact_summary(news.get("summary", ""), news.get("title", ""), 90)
        highlight_items.append('<div class="highlight"><span>市场要闻 · %s</span><b>%s</b>%s</div>'
                               % (esc(news.get("time", "")), title,
                                  ('<p>%s</p>' % esc(summary)) if summary else ''))
    for report in select_reports(brief, 2):
        title = esc(report.get("title", ""))
        if report.get("url"):
            title = '<a href="%s" target="_blank">%s</a>' % (esc(report["url"]), title)
        summary = report.get("summary", "")
        meta = report.get("meta", "")
        highlight_items.append('<div class="highlight"><span>研报 · %s · %s</span><b>%s</b>%s</div>'
                               % (esc(report.get("stock", "")), esc(meta), title,
                                  ('<p>%s</p>' % esc(summary)) if summary else ''))
    today_block = ('<h2>今日要点</h2><div class="highlights">%s</div>' % "".join(highlight_items)
                   if highlight_items else "")
    output = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta http-equiv="Cache-Control" content="no-cache, no-store, must-revalidate">
<meta http-equiv="Pragma" content="no-cache">
<meta http-equiv="Expires" content="0">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<title>每日投资信息简报</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}body{background:#fff;color:#111;font:15px/1.65 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}.wrap{max-width:760px;margin:auto;padding:24px 16px 56px}header{border-bottom:2px solid #111;padding-bottom:16px}.kicker{font-size:11px;letter-spacing:.16em;color:#888}h1{font-size:24px;margin:6px 0}.sub,.tip{color:#777;font-size:13px}.cards{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin:20px 0}.card{background:#f6f6f6;border-radius:10px;padding:14px}.card span{display:block;color:#777;font-size:12px}.card b{font-size:24px}.entry{display:block;border:2px solid #111;border-radius:10px;padding:18px;color:#111;text-decoration:none;margin:18px 0}.entry b{display:block;font-size:17px}.entry span{color:#777;font-size:13px}h2{font-size:17px;margin-top:28px;padding-top:14px;border-top:1px solid #ddd}.report{display:flex;justify-content:space-between;gap:12px;padding:13px 14px;border:1px solid #ddd;border-radius:9px;margin-top:9px;color:#111;text-decoration:none}.report span{color:#888;font-size:12px}.warning{border:1px solid #999;padding:10px;margin-top:14px;color:#555;font-size:13px}footer{margin-top:32px;border-top:1px solid #ddd;padding-top:14px;color:#888;font-size:12px}@media(max-width:520px){h1{font-size:21px}.cards{gap:7px}.card{padding:10px}.card b{font-size:20px}}
.quotes{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-top:12px}.quote{border:1px solid #ddd;border-radius:10px;padding:13px 14px;background:#fafafa}.quote span{display:block;color:#777;font-size:12px}.quote b{display:block;font-size:21px;margin:3px 0;font-variant-numeric:tabular-nums}.quote small{font-size:11px;font-weight:400;color:#888}.coal{border:1px solid #ddd;border-radius:10px;padding:14px;margin-top:10px}.coal-row{display:flex;justify-content:space-between;align-items:center;gap:12px}.coal span{display:block;color:#777;font-size:12px}.coal b{display:block;font-size:22px;margin-top:3px}.coal small{font-size:12px;font-weight:400}.coal a{color:#111}.coal-chart{display:block;width:100%%;height:82px;margin-top:8px}
.highlights{border:1px solid #ddd;border-radius:10px;padding:4px 14px}.highlight{padding:11px 0;border-bottom:1px solid #eee}.highlight:last-child{border-bottom:none}.highlight>span{display:block;color:#888;font-size:11px;margin-bottom:3px}.highlight>b{display:block;font-size:14px;line-height:1.5}.highlight a{color:#111;text-decoration:none}.highlight a:hover{text-decoration:underline}.highlight p{font-size:12.5px;color:#555;margin-top:4px}
</style></head><body><main class="wrap">
<header><div class="kicker">DAILY INVESTMENT BRIEF</div><h1>每日投资简报</h1><div class="sub">最新日期 %s · 覆盖 9 只跟踪标的 · GitHub 自动更新</div></header>
<a class="entry" href="reports/%s?v=%s"><b>查看今日简报 →</b><span>一页看完：行情、公司重点、市场要闻</span></a>
%s
%s%s%s
<h2>历史简报</h2><p class="tip">自动保留最近 5 份日报。</p>%s
<footer>白底黑白灰 · 数据源：东方财富、Yahoo Finance<br>仅供研究参考，不构成投资建议。本页面不包含实盘持仓与交易信号。</footer>
</main></body></html>""" % (
        esc(date), esc(latest_name), esc(version), today_block, commodity_block, coal_block, warning, links)
    with open(os.path.join(SITE, "index.html"), "w", encoding="utf-8") as handle:
        handle.write(output)
    shutil.copy2(latest.replace(".html", ".json"), os.path.join(SITE, "latest.json"))
    print("GitHub 面板已生成：%s（日期 %s，归档 %d 份，警告 %d 条）" % (SITE, date, len(archive), len(errors)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
