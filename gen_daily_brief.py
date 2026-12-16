#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
每日投资信息简报 gen_daily_brief.py
  - 抓取 9 只标的的公告/财报、机构研报摘要
  - 大宗商品行情（Brent 原油 / 黄金 / 铜 / 天然气）
  - 东方财富 7x24 市场要闻（按持仓与商品关键词筛选）
  - 输出 daily_brief_YYYY-MM-DD.html + .json
配色严格白底 + 黑白灰，不使用任何彩色。
用法: python3 gen_daily_brief.py [--end YYYY-MM-DD]
"""
import json, os, sys, re, ssl, time, html, difflib, urllib.request, urllib.parse
import concurrent.futures
from datetime import datetime, timedelta

try:
    from opencc import OpenCC
    _OPENCC = OpenCC('t2s')
except Exception:
    try:
        from zh_simplify import to_simplified as _builtin_to_simplified
    except Exception:
        _builtin_to_simplified = None
    _OPENCC = None

BASE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(BASE, '.cache')
os.makedirs(CACHE, exist_ok=True)

_ctx = ssl.create_default_context()
_ctx.check_hostname = False
_ctx.verify_mode = ssl.CERT_NONE
_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36',
    'Referer': 'https://finance.eastmoney.com/',
}

STOCKS = [
    {'code': '600941', 'name': '中国移动'},
    {'code': '600938', 'name': '中国海油'},
    {'code': '600036', 'name': '招商银行'},
    {'code': '600900', 'name': '长江电力'},
    {'code': '000858', 'name': '五粮液'},
    {'code': '601899', 'name': '紫金矿业'},
    {'code': '601088', 'name': '中国神华'},
    {'code': '600111', 'name': '北方稀土'},
    {'code': '688825', 'name': '长鑫科技'},
]

# 财报类公告关键词
FIN_RE = re.compile(r'年度报告|半年度报告|季度报告|业绩预告|业绩快报|利润分配|分红派息|财务报表')
# 重大事项关键词
MAJOR_RE = re.compile(r'增持|减持|回购|重大合同|收购|重组|资产注入|股权激励|股东大会|董事会决议|关联交易|解禁|定增|可转债')

# 市场要闻筛选关键词（持仓 + 商品 + 宏观）
NEWS_KW = ['中国移动', '中国海油', '招商银行', '长江电力', '五粮液', '紫金矿业', '中国神华',
           '北方稀土', '长鑫科技', '中海油', '中移动', '原油', '布伦特', '油价', '黄金', '金价',
           '铜价', '稀土', '煤炭', '电价', '电力', '白酒', '银行', '运营商', 'DRAM', '存储',
           'A股', '沪指', '央行', '降准', '降息', '美联储', '证监会', '国常会', 'CPI', 'PMI']

# 简报不展示程式化、程序性信息，避免月报表和法律意见挤占真正的重要事项。
LOW_VALUE_TITLE_RE = re.compile(
    r'月报表|翌日披露报表|法律意见书|独立意见|专项报告|会议资料|召开.*通知|'
    r'管理办法|可行性分析|H股市场公告|英文版|前十名股东|股份变动情况|投资者关系活动记录表'
)
MATERIAL_TITLE_RE = re.compile(
    r'年度报告|半年度报告|季度报告|业绩预告|业绩快报|利润分配|分红|回购|增持|减持|'
    r'收购|重组|资产注入|股权激励|定增|可转债|重大合同|中标|董事会决议|股东会决议|'
    r'关联交易|解禁|配售|新股|运营数据|套期保值'
)
# 媒体评论/科普软文类快讯：常被“黄金”“央行”等弱词误命中，但对持仓无直接信息价值。
NOISE_NEWS_RE = re.compile(
    r'北京商报|别急着|抄作业|看过来|到底是啥|稳的到底|普通人|该怎么看|如何看|'
    r'年度展望|年度策略|十大预测|看这里|一文看懂|深度解读'
)
# 财务数据信号：营收、利润、同比等硬数据，用于优先选取有实质内容的条目。
FIN_DATA_RE = re.compile(
    r'营业收入|营收|净利润|归母净利润|利润总额|毛利率|每股收益|'
    r'同比|环比|亿元|万元|元/股|PE|营收'
)
# 程序性/事务性公告：无经营数据，优先级最低。
PROCEDURAL_RE = re.compile(
    r'董事会决议|股东会决议|股东大会决议|监事会决议|召开.*通知|法律意见|'
    r'独立意见|专项报告|风险持续评估|会计估计变更|董事名单|辞任|委任|聘任|'
    r'人事|总法律顾问|管理制度|考核办法|募集资金'
)


def _get(url, timeout=20):
    req = urllib.request.Request(url, headers=_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout, context=_ctx) as r:
        return r.read().decode('utf-8', 'ignore')


def _get_json(url, timeout=20):
    return json.loads(_get(url, timeout))


def _cache_path(name, end):
    return os.path.join(CACHE, f'brief_{name}_{end}.json')


def _cache_write(name, end, data):
    try:
        with open(_cache_path(name, end), 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception:
        pass


def _safe_date(s):
    if not s:
        return ''
    m = re.match(r'(\d{4}-\d{2}-\d{2})', str(s))
    return m.group(1) if m else str(s)[:10]


# ---------------- 内容摘要抽取 ----------------
SUMMARY_KW = [
    '营收', '营业收入', '归母净利润', '净利润', '同比增长', '同比下降', '环比',
    '金额', '合同', '中标', '中标价', '回购', '增持', '减持', '分红', '派息',
    '每股', '目标价', '评级', '盈利预测', '预计', '计划', '完成', '实施', '申请',
    '批准', '股东大会', '董事会', '收购', '重组', '资产注入', '定增', '可转债',
    '解禁', '毛利率', '现金流', '风险', '算力', '煤炭', '煤价', '油价', '金价',
]


def _to_simplified(text):
    text = str(text or '')
    if _OPENCC:
        return _OPENCC.convert(text)
    return _builtin_to_simplified(text) if _builtin_to_simplified else text


def _simplify_data(value):
    if isinstance(value, str):
        return _to_simplified(value)
    if isinstance(value, list):
        return [_simplify_data(item) for item in value]
    if isinstance(value, dict):
        return {key: _simplify_data(item) for key, item in value.items()}
    return value


def _clean_text(text):
    text = _to_simplified(html.unescape(str(text or '')))
    text = re.sub(r'<[^>]+>', ' ', text)
    text = text.replace('\r', '\n')
    text = re.sub(r'[ \t\u3000]+', ' ', text)
    text = re.sub(r'\n+', '\n', text)
    return text.strip()


def _split_sentences(text):
    text = _clean_text(text)
    parts = re.split(r'(?<=[。！？；])|\n+', text)
    out = []
    for part in parts:
        part = part.strip(' \t·-')
        if len(part) > 140:
            subparts = re.split(
                r'(?=(?:就根據|相关计划|相關股份計劃|已發行股份變動|每股發行|期末結存|截至本日|本公司|本報告|我们预计|歸母净利润|归母净利润|营业收入|同比|截止))',
                part,
            )
            out.extend(p.strip(' \t·-') for p in subparts if len(p.strip()) >= 8)
        elif len(part) >= 8:
            out.append(part)
    return out


def compact_summary(text, title='', max_chars=120):
    """从既有摘要中选出一句完整、短小的重点；找不到就留空，绝不硬截断。"""
    candidates = []
    for sentence in _split_sentences(text):
        sentence = sentence.strip()
        if not (8 <= len(sentence) <= max_chars):
            continue
        if not re.search(r'[。！？；]$', sentence):
            continue
        if sentence.count('（') != sentence.count('）') or sentence.count('(') != sentence.count(')'):
            continue
        if re.match(r'^[度年月日末项次第,\uff0c;；、]', sentence):
            continue
        if re.search(r'证券代码|证券简称|公告编号|保证本公告|全体董事|真实性、准确性|完整性|免责声明|郑重声明|会计师事务所|Floor|Plaza|Beijing|地址|电话|传真|出席会议|董事会秘书|公司律师|会议召开|召开方式', sentence):
            continue
        candidates.append(sentence[:-1] + '。' if sentence.endswith('；') else sentence)
    if not candidates:
        return ''
    title_words = set(re.findall(r'[\u4e00-\u9fff]{2,}', title or ''))
    def score(sentence):
        value = 0
        has_number = bool(re.search(r'\d', sentence))
        for keyword in SUMMARY_KW:
            if keyword in sentence:
                value += 3 if has_number else 2
        if has_number:
            value += 2
        if re.search(r'\d+(?:\.\d+)?\s*(?:%|％|亿元|万元|港元|美元|元/股|股|元/吨)', sentence):
            value += 3
        if any(word in sentence for word in title_words):
            value += 3
        if re.search(r'风险提示|本报告', sentence):
            value -= 5
        return value
    return sorted(candidates, key=lambda s: (-score(s), len(s)))[0]


def summarize_text(text, title='', max_chars=120, max_sentences=1):
    """简报抽取式摘要：只保留完整短句，避免把表格和长段落堆进页面。"""
    summary = compact_summary(text, title, max_chars)
    return summary if summary else ''


def fetch_announcement_summary(art_code, title='', code=''):
    if not art_code:
        return ''
    for host in ('np-cnotice-stock.eastmoney.com', 'np-anotice-stock.eastmoney.com'):
        try:
            url = ('https://%s/api/content/ann?art_code=%s'
                   '&client_source=web&page_index=1' % (host, art_code))
            data = _get_json(url, timeout=15).get('data') or {}
            summary = summarize_text(data.get('notice_content', ''), title, 120, 1)
            if summary:
                return summary
        except Exception:
            time.sleep(0.5)
    if code:
        try:
            url = 'https://r.jina.ai/http://data.eastmoney.com/notices/detail/%s/%s.html' % (code, art_code)
            request = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'text/plain'})
            with urllib.request.urlopen(request, timeout=30, context=_ctx) as response:
                text = response.read().decode('utf-8', 'ignore')
            if 'Markdown Content:' in text:
                text = text.split('Markdown Content:', 1)[1]
            text = re.sub(r'(?<=[。！？；])', '\n', text)
            return summarize_text(text, title, 120, 1)
        except Exception:
            pass
    return ''


def fetch_report_summary(info_code, title=''):
    if not info_code:
        return ''
    try:
        url = 'https://data.eastmoney.com/report/info/%s.html' % info_code
        text = _get(url, timeout=20)
        match = re.search(r'var\s+zwinfo\s*=\s*(\{.*?\})\s*;\s*</script>', text, re.S)
        if not match:
            return ''
        data = json.loads(match.group(1))
        return summarize_text(data.get('notice_content', ''), title, 140, 1)
    except Exception:
        return ''


# ---------------- 公告 ----------------
def fetch_announcements(code, limit=30):
    url = ('https://np-anotice-stock.eastmoney.com/api/security/ann?sr=-1&page_size=%d'
           '&page_index=1&ann_type=A&client_source=web&stock_list=%s' % (limit, code))
    d = _get_json(url)
    out = []
    for it in (d.get('data') or {}).get('list', []):
        cols = [c.get('column_name', '') for c in (it.get('columns') or [])]
        title = it.get('title') or it.get('title_ch') or ''
        cat = '其他'
        if FIN_RE.search(title) or any(FIN_RE.search(c) for c in cols):
            cat = '财报'
        elif MAJOR_RE.search(title) or any(MAJOR_RE.search(c) for c in cols):
            cat = '重大事项'
        out.append({
            'date': _safe_date(it.get('notice_date') or it.get('display_time')),
            'title': title,
            'cat': cat,
            'cols': cols,
            'code': code,
            'art_code': it.get('art_code', ''),
            'url': 'https://data.eastmoney.com/notices/detail/%s/%s.html' % (code, it.get('art_code', '')),
        })
    return out


# ---------------- 研报 ----------------
def fetch_reports(code, begin, end, limit=3):
    url = ('https://reportapi.eastmoney.com/report/list?cb=&industryCode=*&pageSize=100'
           '&industry=*&rating=&ratingchange=&beginTime=%s&endTime=%s&pageNo=1&fields='
           '&qType=0&orgCode=&code=%s&rcode=&p=1&pageNum=1' % (begin, end, code))
    d = _get_json(url)
    rows = d.get('data') or []
    rows = sorted(rows, key=lambda x: x.get('publishDate', ''), reverse=True)[:limit]
    out = []
    for it in rows:
        eps = it.get('predictThisYearEps') or ''
        eps = ('%.2f' % float(eps)) if eps else ''
        pe = it.get('predictThisYearPe') or ''
        pe = ('%.1f' % float(pe)) if pe else ''
        aim = it.get('indvAimPriceT') or it.get('indvAimPriceL') or ''
        out.append({
            'date': _safe_date(it.get('publishDate')),
            'title': it.get('title', ''),
            'org': it.get('orgSName') or it.get('orgName', ''),
            'rating': it.get('emRatingName', ''),
            'rating_change': it.get('ratingChange', 0),  # 3维持 2上调 1下调(东财口径)
            'researcher': it.get('researcher', ''),
            'eps': eps,
            'pe': pe,
            'aim': aim,
            'industry': it.get('indvInduName', ''),
            'info_code': it.get('infoCode', ''),
            'url': 'https://data.eastmoney.com/report/info/%s.html' % it.get('infoCode', ''),
        })
    return out


# ---------------- 大宗商品与煤炭 ----------------
COMMODITIES = [
    ('BZ=F', 'Brent原油', 'USD/桶', '600938'),
    ('GC=F', 'COMEX黄金', 'USD/盎司', '601899'),
    ('HG=F', 'COMEX铜', 'USD/磅', '601899'),
    ('NG=F', 'NYMEX天然气', 'USD/MMBtu', '600900'),
    ('CSI-COAL', '中证煤炭指数', '点', '601088'),
]


def fetch_coal_index(end):
    """中证煤炭指数（399998），东方财富日线，收盘价计算日/周/月变动。"""
    url = ('https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=0.399998'
           '&klt=101&fqt=0&lmt=70&end=20500101&iscca=1'
           '&fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61')
    # 新浪备用源：避免单一节点握手超时导致指数整项缺失
    try:
        sina_url = ('https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/'
                    'CN_MarketData.getKLineData?symbol=sz399998&scale=240&ma=no&datalen=70')
        headers = {'User-Agent': _HEADERS['User-Agent'], 'Referer': 'https://finance.sina.com.cn/'}
        request = urllib.request.Request(sina_url, headers=headers)
        with urllib.request.urlopen(request, timeout=20, context=_ctx) as response:
            rows = json.loads(response.read().decode('utf-8', 'ignore'))
        closes = [float(row['close']) for row in rows if float(row['close']) > 0]
        if not closes:
            raise ValueError('新浪未返回中证煤炭指数行情')
        return {'price': round(closes[-1], 2), 'prev': round(closes[-2], 2),
                'closes': closes, 'source': '新浪财经', 'data_date': rows[-1].get('day', '')}
    except Exception:
        pass
    last_err = None
    for attempt in range(4):
        try:
            request_url = url.replace('push2his.eastmoney.com', 'query2.eastmoney.com') if attempt % 2 else url
            headers = {'User-Agent': _HEADERS['User-Agent'], 'Referer': 'https://quote.eastmoney.com/'}
            request = urllib.request.Request(request_url, headers=headers)
            with urllib.request.urlopen(request, timeout=20, context=_ctx) as response:
                payload = json.loads(response.read().decode('utf-8', 'ignore'))
            data = payload.get('data') or {}
            rows = data.get('klines') or []
            closes = [float(row.split(',')[2]) for row in rows if float(row.split(',')[2]) > 0]
            if not closes:
                raise ValueError('东方财富未返回中证煤炭指数行情')
            return {'price': round(closes[-1], 2), 'prev': round(closes[-2], 2),
                    'closes': closes, 'source': '东方财富'}
        except Exception as e:
            last_err = e
            time.sleep(2 * (attempt + 1))
    raise last_err


COAL_SUMMARY_URLS = [
    'https://list1.m.mysteel.com/zhishi/qhd5500dlmjgzxxqyd.html',
    'https://list1.mysteel.com/zhishi/qhdgQ5500dlmjg.html',
    'https://list1.mysteel.com/zhishi/dlmQ5500scj.html',
]


def _parse_coal_summary_points(summary, end):
    """从 Mysteel 智能摘要抽取“日期-价格”点，用于简报内的轻量走势图。"""
    report_date = datetime.strptime(end, '%Y-%m-%d').date()
    points = {}
    pattern = r'(\d{1,2})月(\d{1,2})日(?:至(\d{1,2})日)?[^。；]{0,40}?(\d{3,4}(?:\.\d+)?)\s*元/吨'
    for match in re.finditer(pattern, summary):
        month, start_day, end_day, price = match.groups()
        try:
            for day in range(int(start_day), int(end_day or start_day) + 1):
                day_date = report_date.replace(month=int(month), day=day)
                if day_date > report_date:
                    day_date = day_date.replace(year=day_date.year - 1)
                points[day_date.isoformat()] = float(price)
        except ValueError:
            continue
    return points


def fetch_qinhuangdao_coal(end):
    """秦皇岛Q5500公开摘要与日期价格点；非实时行情。"""
    records = []
    for url in COAL_SUMMARY_URLS:
        try:
            text = _get(url)
            match = re.search(r'<meta name="ai-summary" content="([^"]+)"', text)
            if not match:
                continue
            summary = html.unescape(match.group(1).replace('&quot;', '"'))
            points = _parse_coal_summary_points(summary, end)
            if points:
                records.append((max(points), url, summary, points))
        except Exception:
            continue
    if not records:
        raise ValueError('Mysteel未返回秦皇岛Q5500价格摘要')
    quote_date, url, summary, points = max(records, key=lambda item: (item[0], len(item[3])))
    history = [{'date': day, 'price': price} for day, price in sorted(points.items())]
    return {'name': '秦皇岛Q5500动力煤', 'price': points[quote_date],
            'unit': '元/吨', 'date': quote_date, 'summary': summary,
            'source': 'Mysteel公开智能摘要', 'url': url, 'history': history}


# 本地缓存文件映射（由 oil.py / metal.py 每日信号脚本更新，数据新鲜完整）
LOCAL_CACHE = {
    'BZ=F': 'brent_crude.json',
    'GC=F': 'gold.json',
    'HG=F': 'copper.json',
}


def _load_local_cache(sym, end):
    """优先读取 oil.py/metal.py 维护的本地缓存，返回 [[date,o,c,h,l,v],...]"""
    fn = LOCAL_CACHE.get(sym)
    if not fn:
        return []
    path = os.path.join(CACHE, fn)
    if not os.path.exists(path):
        return []
    try:
        d = json.load(open(path, encoding='utf-8'))
        rows = d.get('data', [])
        cache_end = d.get('end', '')
        # 缓存需覆盖到目标日期附近（允许1天误差，避免盘后当天缓存未更新）
        if cache_end >= (datetime.strptime(end, '%Y-%m-%d') - timedelta(days=1)).strftime('%Y-%m-%d'):
            return rows
    except Exception:
        pass
    return []


def fetch_commodity(sym, end):
    """返回近60日日线收盘序列 + prev。优先本地缓存，过期联网重试"""
    if sym == 'CSI-COAL':
        return fetch_coal_index(end)
    rows = _load_local_cache(sym, end)
    if rows:
        closes = [float(r[2]) for r in rows if float(r[2]) > 0]
        prev = closes[-2] if len(closes) > 1 else (closes[-1] if closes else 0)
        return {'price': closes[-1] if closes else 0, 'prev': prev,
                'closes': closes[-90:], 'source': 'cache'}

    # 缓存不可用 → 联网，query1/query2 双域轮换 + 退避重试（防 429）
    # Yahoo 对带东方财富 Referer 的请求敏感，这里用干净的浏览器头
    yahoo_headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0 Safari/537.36'}
    last_err = None
    for attempt in range(4):
        host = 'query1' if attempt % 2 == 0 else 'query2'
        url = 'https://%s.finance.yahoo.com/v8/finance/chart/%s?range=3mo&interval=1d' % (host, sym)
        try:
            req = urllib.request.Request(url, headers=yahoo_headers)
            with urllib.request.urlopen(req, timeout=20, context=_ctx) as r:
                d = json.loads(r.read().decode('utf-8', 'ignore'))
            res = (d.get('chart') or {}).get('result') or [{}]
            r = res[0]
            q = ((r.get('indicators') or {}).get('quote') or [{}])[0]
            closes = [c for c in (q.get('close') or []) if c is not None]
            m = r.get('meta') or {}
            price = m.get('regularMarketPrice') or (closes[-1] if closes else 0)
            # 统一用收盘序列倒数第二天算日涨跌，chartPreviousClose 对部分期货返回过期值
            prev = closes[-2] if len(closes) > 1 else price
            return {'price': round(price, 3) if price else 0,
                    'prev': round(prev, 3) if prev else 0,
                    'closes': [round(c, 3) for c in closes], 'source': 'network'}
        except Exception as e:
            last_err = e
            time.sleep(2 * (attempt + 1))  # 2s, 4s, 6s, 8s 退避
    raise last_err


def _pct(cur, base):
    return (cur / base - 1) * 100 if base else 0


def _pct_rank(series, cur):
    if not series:
        return 0
    s = sorted(series)
    return sum(1 for x in s if x <= cur) / len(s) * 100


def build_commodities(end):
    out = []
    for sym, name, unit, rel in COMMODITIES:
        try:
            d = fetch_commodity(sym, end)
            cl = d['closes']
            cur = d['price']
            day = _pct(cur, d['prev'])
            week = _pct(cur, cl[-6]) if len(cl) >= 6 else 0
            month = _pct(cur, cl[-22]) if len(cl) >= 22 else 0
            rank = _pct_rank(cl[-60:], cur)
            ma20 = sum(cl[-20:]) / min(20, len(cl[-20:])) if cl else 0
            trend = '上行' if cur > ma20 else '下行'
            out.append({'sym': sym, 'name': name, 'unit': unit, 'rel': rel,
                        'price': cur, 'day': round(day, 2), 'week': round(week, 2),
                        'month': round(month, 2), 'rank': round(rank, 1), 'trend': trend,
                        'source': d.get('source', ''), 'data_date': d.get('data_date', '')})
        except Exception as e:
            out.append({'sym': sym, 'name': name, 'unit': unit, 'rel': rel,
                        'price': 0, 'day': 0, 'week': 0, 'month': 0, 'rank': 0,
                        'trend': '无数据', 'error': str(e)})
        time.sleep(1.2)  # 联网商品间加延迟，避免 Yahoo 限流
    return out


# ---------------- 市场要闻 ----------------
def fetch_news(limit=60):
    url = 'https://newsapi.eastmoney.com/kuaixun/v1/getlist_102_ajaxResult_%d_1_.html' % limit
    txt = _get(url)
    m = re.search(r'var ajaxResult=(\{.*\})', txt, re.S)
    if not m:
        return []
    d = json.loads(m.group(1))
    out = []
    for it in (d.get('LivesList') or []):
        title = it.get('title') or it.get('simtitle') or ''
        dige = it.get('digetitle') or it.get('digest') or ''
        text = (title + ' ' + dige).strip()
        matched = [k for k in NEWS_KW if k in text]
        summary = _clean_text(dige)
        if title and summary.startswith(title):
            summary = summary[len(title):].lstrip(' ：:')
        summary = summarize_text(summary, title, 90, 1) if summary else ''
        out.append({
            'time': (it.get('showtime') or it.get('pubtime') or '')[:16],
            'title': title or dige,
            'summary': summary,
            'matched': matched,
            'url': it.get('url_w') or it.get('url_unique') or '',
        })
    return out


# ---------------- 组装 ----------------
def build(end):
    begin = (datetime.strptime(end, '%Y-%m-%d') - timedelta(days=180)).strftime('%Y-%m-%d')
    brief = {'date': end, 'generated': datetime.now().strftime('%Y-%m-%d %H:%M'),
             'stocks': [], 'commodities': [], 'news': [], 'errors': []}

    commodities = build_commodities(end)
    brief['commodities'] = commodities
    try:
        brief['qinhuangdao_coal'] = fetch_qinhuangdao_coal(end)
    except Exception as e:
        brief['qinhuangdao_coal'] = {'error': str(e)}
        brief['errors'].append('秦皇岛煤价: %s' % e)

    for s in STOCKS:
        item = {'code': s['code'], 'name': s['name'], 'ann': [], 'reports': [], 'errors': []}
        try:
            item['ann'] = fetch_announcements(s['code'])
        except Exception as e:
            item['errors'].append('公告: %s' % e)
        try:
            item['reports'] = fetch_reports(s['code'], begin, end)
        except Exception as e:
            item['errors'].append('研报: %s' % e)
        brief['stocks'].append(item)
        time.sleep(0.1)

    # 为页面实际展示的近期公告与研报补充内容摘要。
    cutoff = (datetime.strptime(end, '%Y-%m-%d') - timedelta(days=30)).strftime('%Y-%m-%d')
    summary_jobs = []
    for stock in brief['stocks']:
        recent = [ann for ann in stock['ann']
                  if cutoff <= ann.get('date', '') <= end and not LOW_VALUE_TITLE_RE.search(ann.get('title', ''))][:3]
        for ann in stock['ann']:
            ann['summary'] = ''
        for ann in recent:
            summary_jobs.append(('ann', ann))
        for report in stock['reports']:
            report['summary'] = ''
            summary_jobs.append(('report', report))

    def enrich_summary(job):
        kind, item = job
        if kind == 'ann':
            item['summary'] = fetch_announcement_summary(item.get('art_code', ''), item.get('title', ''), item.get('code', ''))
        else:
            item['summary'] = fetch_report_summary(item.get('info_code', ''), item.get('title', ''))
        return item

    if summary_jobs:
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor:
            list(executor.map(enrich_summary, summary_jobs))

    try:
        all_news = fetch_news()
        # 优先展示命中关键词的要闻，其余按时间
        hit = [n for n in all_news if n['matched']]
        brief['news'] = hit[:30]
        brief['news_total'] = len(all_news)
    except Exception as e:
        brief['errors'].append('市场要闻: %s' % e)

    return _simplify_data(brief)


# ---------------- 简报筛选 ----------------
def _financial_snippet_from_reports(stock):
    """财报公告正文抓不到时，从该股研报里取一句含财务数据的完整句补充。"""
    for report in stock.get('reports', []):
        for sentence in _split_sentences(report.get('summary', '')):
            sentence = sentence.strip()
            if not (10 <= len(sentence) <= 150):
                continue
            if not re.search(r'[。！？]$', sentence):
                continue
            if len(FIN_DATA_RE.findall(sentence)) >= 2:
                return sentence
    return ''


def _value_score(summary, meta=''):
    """摘要含财务数据越多分越高，作为选条的首要依据。"""
    score = 2 * len(set(FIN_DATA_RE.findall(summary or '')))
    if meta in ('财报', '重大事项'):
        score += 2
    return score


def select_company_items(brief, limit=5):
    """每只股票保留一条信息量最大的消息：财务数据优先，程序性公告降权。"""
    end = datetime.strptime(brief['date'], '%Y-%m-%d').date()
    cutoff_ann = end - timedelta(days=120)  # 财报按季发布，放宽时间窗
    candidates = []
    for stock in brief.get('stocks', []):
        stock_candidates = []
        for ann in stock.get('ann', []):
            try:
                day = datetime.strptime(ann.get('date', ''), '%Y-%m-%d').date()
            except Exception:
                continue
            title = ann.get('title', '')
            if day > end or day < cutoff_ann or LOW_VALUE_TITLE_RE.search(title):
                continue
            is_fin = ann.get('cat') == '财报' or bool(re.search(r'(季度|半年度|年度)报告|业绩(预告|快报)', title))
            is_major = ann.get('cat') == '重大事项' or MATERIAL_TITLE_RE.search(title)
            if not is_fin and not is_major:
                continue
            summary = compact_summary(ann.get('summary', ''), title, 140)
            # 财报类若抓不到正文，用研报财务数据补齐，保证“出数据”。
            if is_fin and not summary:
                summary = _financial_snippet_from_reports(stock)
            if not summary:
                summary = compact_summary(ann.get('summary', ''), title, 200)
            meta = ann.get('cat', '')
            procedural = bool(PROCEDURAL_RE.search(title)) and not is_fin
            fresh = max(0, 60 - (end - day).days)
            # 数据价值为主，新鲜度为辅；程序性公告大幅降权。
            score = _value_score(summary, meta) * 10 + fresh + (12 if is_fin else 0) - (40 if procedural else 0)
            stock_candidates.append((score, {
                'kind': '公告', 'stock': stock.get('name', ''), 'date': ann.get('date', ''),
                'title': title, 'summary': summary,
                'url': ann.get('url', ''), 'meta': meta,
            }))
        # 研报也纳入候选，按财务数据打分；无公告或数据更丰富时可胜出。
        for report in stock.get('reports', []):
            try:
                day = datetime.strptime(report.get('date', ''), '%Y-%m-%d').date()
            except Exception:
                continue
            if day > end or day < cutoff_ann:
                continue
            summary = compact_summary(report.get('summary', ''), report.get('title', ''), 140)
            meta = ' · '.join(x for x in (report.get('org', ''), report.get('rating', ''),
                                           ('目标价 ' + str(report['aim'])) if report.get('aim') else '') if x)
            fresh = max(0, 60 - (end - day).days)
            score = _value_score(summary) * 10 + fresh
            stock_candidates.append((score, {
                'kind': '研报', 'stock': stock.get('name', ''), 'date': report.get('date', ''),
                'title': report.get('title', ''), 'summary': summary,
                'url': report.get('url', ''), 'meta': meta,
            }))
        if stock_candidates:
            candidates.append(max(stock_candidates, key=lambda x: x[0]))
    candidates.sort(key=lambda x: (-x[0], x[1].get('date', '')))
    return [item for _, item in candidates[:limit]]


def key_point(text, max_chars=100):
    """提炼一句简单而重要的要点：只保留完整、有实质信息的句子。

    过滤掉从正文中间切断的残句（如“过计划募集资金金额的部分。”）、
    纯标题复述（如“公司 2026 年第三季度报告。”）和各类套话，
    并优先选择含财务数据、金额、比例或经营结论的句子。
    """
    junk_re = re.compile(
        r'详见|登载|网站|www\.|http|sse\.com\.cn|用户应|独立判断|'
        r'是否存在减持计划|减持计划：|具体内容|公告编号|证券代码|证券简称|'
        r'保证本|全体董事|真实性、准确性|免责声明|郑重声明|会计师事务所|'
        r'法律意见书|律师事务所|备查文件|召集|召开程序符合|募集说明书相关条款'
    )
    # 被从中间切断后常见的残句开头（保留“其中”这类正常句首）
    frag_re = re.compile(r'^(过[计超]?划|品、|期权益|元/股|股，|者|并|但|而|则|又|更|最)')
    best = None
    for sentence in _split_sentences(text or ''):
        s = sentence.strip()
        if not (12 <= len(s) <= max_chars):
            continue
        if not re.search(r'[。！？]$', s):
            continue
        if s.count('（') != s.count('）') or s.count('(') != s.count(')'):
            continue
        if junk_re.search(s) or frag_re.match(s):
            continue
        # 纯标题复述：去掉公司名、年份、报告字样后，中文字符太少
        core = re.sub(r'^[\u4e00-\u9fff]{2,10}?(集团)?(股份)?(有限)?公司', '', s)
        core = re.sub(r'20\d{2}\s*年?', '', core)
        core = re.sub(r'(第[一二三四]季度|年度|半年度|季度)?报告', '', core)
        if len(re.findall(r'[\u4e00-\u9fff]', core)) < 8:
            continue
        score = 0
        if re.search(r'\d', s):
            score += 2
        if FIN_DATA_RE.search(s):
            score += 4
        if re.search(r'增持|减持|回购|分红|派息|中标|合同|收购|重组|预计|'
                     r'盈利预测|评级|目标价|毛利率|现金流|完成|实施', s):
            score += 3
        if score < 2:
            continue
        if best is None or score > best[0] or (score == best[0] and len(s) < len(best[1])):
            best = (score, s)
    if best:
        return best[1]
    # 补救：正文常被从中间截断（如“股，回购最低价格 22.58 元/股…”），
    # 按逗号/分号切出含财务数据的完整片段，拼回句号。
    for sentence in _split_sentences(text or ''):
        for part in re.split(r'[，,；;]', sentence):
            s = part.strip(' 　·-')
            if not (12 <= len(s) <= max_chars):
                continue
            if s.count('（') != s.count('）') or s.count('(') != s.count(')'):
                continue
            if junk_re.search(s):
                continue
            if not re.search(r'\d', s) or not FIN_DATA_RE.search(s):
                continue
            if len(re.findall(r'[\u4e00-\u9fff]', s)) < 8:
                continue
            return s.rstrip('。，,；; ') + '。'
    return ''


def build_stock_cards(brief):
    """为每只股票生成一张卡片：财务数据 + 最新重要公告 + 最新研报观点。"""
    end = datetime.strptime(brief['date'], '%Y-%m-%d').date()
    cutoff = end - timedelta(days=120)
    cards = []
    for stock in brief.get('stocks', []):
        name = stock.get('name', '')
        code = stock.get('code', '')
        anns = sorted(stock.get('ann', []), key=lambda a: a.get('date', ''), reverse=True)
        reports = sorted(stock.get('reports', []), key=lambda r: r.get('date', ''), reverse=True)

        # 1) 财务数据句：优先财报公告摘要，抓不到则用研报财务句。
        financial = ''
        for ann in anns:
            try:
                day = datetime.strptime(ann.get('date', ''), '%Y-%m-%d').date()
            except Exception:
                continue
            title = ann.get('title', '')
            is_fin = ann.get('cat') == '财报' or bool(re.search(r'(季度|半年度|年度)报告|业绩(预告|快报)', title))
            if not is_fin or day > end or day < cutoff or LOW_VALUE_TITLE_RE.search(title):
                continue
            financial = compact_summary(ann.get('summary', ''), title, 150)
            if financial:
                break
        if not financial:
            financial = _financial_snippet_from_reports(stock)

        # 2) 重要公告：在多篇里挑“有重要内容要点”的一条，避免只给出程序性标题。
        ann_item = None
        ann_fallback = None
        for ann in anns:
            try:
                day = datetime.strptime(ann.get('date', ''), '%Y-%m-%d').date()
            except Exception:
                continue
            title = ann.get('title', '')
            if day > end or day < cutoff or LOW_VALUE_TITLE_RE.search(title):
                continue
            if PROCEDURAL_RE.search(title):
                continue
            point = key_point(ann.get('summary', ''))
            item = {
                'title': title, 'date': ann.get('date', ''), 'url': ann.get('url', ''),
                'cat': ann.get('cat', ''), 'summary': point,
            }
            if ann_fallback is None:
                ann_fallback = item
            if point:
                ann_item = item
                break
        if ann_item is None:
            ann_item = ann_fallback

        # 3) 最新研报观点：机构 · 评级 · 目标价 + 一句重要结论。
        # 优先挑与“财务行”不同的句子，避免同一只卡片里两行重复。
        report_item = None
        report_fallback = None
        report_candidates = []
        for report in reports:
            try:
                day = datetime.strptime(report.get('date', ''), '%Y-%m-%d').date()
            except Exception:
                continue
            if day > end:
                continue
            meta = ' · '.join(x for x in (report.get('org', ''), report.get('rating', ''),
                                          ('目标价 ' + str(report['aim'])) if report.get('aim') else '') if x)
            item = {
                'title': report.get('title', ''), 'date': report.get('date', ''),
                'url': report.get('url', ''), 'meta': meta,
                'summary': key_point(report.get('summary', '')),
            }
            if report_fallback is None:
                report_fallback = item
            if item['summary']:
                report_candidates.append(item)
        fin_text = (financial or '').strip()
        for item in report_candidates:
            if item['summary'].strip() != fin_text:
                report_item = item
                break
        if report_item is None:
            report_item = report_candidates[0] if report_candidates else report_fallback

        cards.append({
            'name': name, 'code': code, 'financial': financial,
            'ann': ann_item, 'report': report_item,
        })
    return cards


def select_reports(brief, limit=9):
    """每只股票取最新一篇研报，形成一页式研报速览。"""
    end = datetime.strptime(brief['date'], '%Y-%m-%d').date()
    result = []
    for stock in brief.get('stocks', []):
        rows = []
        for report in stock.get('reports', []):
            try:
                day = datetime.strptime(report.get('date', ''), '%Y-%m-%d').date()
            except Exception:
                continue
            if day > end:
                continue
            meta = ' · '.join(x for x in (report.get('org', ''), report.get('rating', ''),
                                           ('目标价 ' + str(report['aim'])) if report.get('aim') else '') if x)
            rows.append({
                'stock': stock.get('name', ''), 'date': report.get('date', ''),
                'title': report.get('title', ''), 'summary': compact_summary(report.get('summary', ''), report.get('title', ''), 110),
                'url': report.get('url', ''), 'meta': meta,
            })
        if rows:
            result.append(max(rows, key=lambda item: item.get('date', '')))
        if len(result) >= limit:
            break
    return result


def select_news(brief, limit=4):
    items = []
    for news in brief.get('news', []):
        title = news.get('title', '')
        if not title or LOW_VALUE_TITLE_RE.search(title):
            continue
        if NOISE_NEWS_RE.search(title):
            continue
        items.append(news)
    items.sort(key=lambda n: n.get('time', ''), reverse=True)
    return items[:limit]


def market_overview(brief):
    parts = []
    for item in brief.get('commodities', []):
        if not item.get('price'):
            continue
        arrow = '涨' if item.get('day', 0) > 0 else ('跌' if item.get('day', 0) < 0 else '平')
        parts.append('%s%s%.2f%%' % (item.get('name', ''), arrow, abs(item.get('day', 0))))
    return '；'.join(parts)


# ---------------- HTML ----------------
CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{background:#fff;color:#111;font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;font-size:15px;line-height:1.6;-webkit-font-smoothing:antialiased}
.wrap{max-width:720px;margin:0 auto;padding:20px 16px 48px}
header{border-bottom:2px solid #111;padding-bottom:14px;margin-bottom:18px}
.kicker{font-size:10px;letter-spacing:.18em;color:#8a8a8a;text-transform:uppercase}
h1{font-size:22px;font-weight:600;margin:5px 0 3px}
.sub{font-size:12px;color:#777}
.lead{border:1px solid #111;border-radius:10px;padding:14px 15px;margin:16px 0}
.lead b{font-size:13px}.lead p{font-size:13px;color:#555;margin-top:5px}
h2{font-size:16px;font-weight:600;margin:24px 0 10px;padding-top:12px;border-top:1px solid #e5e5e5}
h2 .n{font-size:11px;color:#aaa;font-weight:400;margin-right:7px}
.tip{font-size:11.5px;color:#888;margin:-4px 0 10px}
.quotes{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
.quote{border:1px solid #ddd;border-radius:9px;padding:10px 11px;background:#fafafa}
.quote span{display:block;color:#777;font-size:10.5px}
.quote b{display:block;font-size:18px;margin:3px 0;font-variant-numeric:tabular-nums}
.quote small{font-size:10px;font-weight:400;color:#888}
.coal-spot{border:1px solid #ddd;border-radius:9px;padding:12px 13px;margin-top:8px;background:#fafafa}
.coal-hd{display:flex;justify-content:space-between;gap:10px;align-items:baseline}.coal-hd span{font-size:10.5px;color:#888}
.coal-price{font-size:22px;font-weight:600;margin:4px 0;font-variant-numeric:tabular-nums}.coal-price small{font-size:11px;color:#777;font-weight:400}
.coal-summary{font-size:12px;color:#555;margin-top:4px}.coal-chart{display:block;width:100%;height:82px;margin-top:8px}.coal-spot a{color:#111}
.brief-item{padding:11px 0;border-bottom:1px solid #eee}
.brief-item:last-child{border-bottom:none}
.item-top{display:flex;align-items:center;gap:7px;font-size:11px;color:#888;margin-bottom:4px}
.item-top b{color:#111;font-size:12px}.item-top time{margin-left:auto}
.badge{border:1px solid #bbb;border-radius:4px;padding:0 5px;color:#666;font-size:10px}
.brief-item>a{color:#111;font-size:14px;font-weight:600;text-decoration:none}
.brief-item>a:hover{text-decoration:underline}
.brief-item p{font-size:12.5px;color:#555;margin-top:4px}
.news-title{font-size:13.5px;font-weight:600}.news-title a{color:#111;text-decoration:none}.news-title a:hover{text-decoration:underline}
.reports{border:1px solid #ddd;border-radius:9px;padding:2px 13px}.report-row{padding:9px 0;border-bottom:1px solid #eee}.report-row:last-child{border-bottom:none}
.report-top{display:flex;justify-content:space-between;gap:10px;align-items:baseline}.report-top b{font-size:13px}.report-top span{font-size:10.5px;color:#999}
.report-row a{display:block;font-size:12.5px;color:#111;text-decoration:none;margin-top:2px}.report-row a:hover{text-decoration:underline}
.report-row .meta{font-size:10.5px;color:#888;margin-top:2px}.report-row p{font-size:11.5px;color:#555;margin-top:3px}
.note{margin-top:22px;padding:12px 13px;background:#f6f6f6;border-radius:8px;font-size:11.5px;color:#777}
footer{margin-top:26px;padding-top:13px;border-top:1px solid #e5e5e5;font-size:10.5px;color:#999}
@media(max-width:560px){.quotes{grid-template-columns:repeat(2,minmax(0,1fr))}.wrap{padding:16px 12px 40px}h1{font-size:20px}}
"""


def esc(s):
    return str(s or '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')


def _num(v, suffix=''):
    if not v:
        return '—'
    a = '▲' if v > 0 else ('▼' if v < 0 else '—')
    return '%s %.2f%s%s' % (a, abs(v), suffix, '')


def render_coal_chart(history):
    """用公开摘要中的日期价格点生成无依赖的黑白 SVG 走势图。"""
    rows = []
    for item in history or []:
        try:
            rows.append((str(item.get('date', '')), float(item['price'])))
        except Exception:
            continue
    if len(rows) < 2:
        return ''
    rows.sort(key=lambda item: item[0])
    values = [item[1] for item in rows]
    low, high = min(values), max(values)
    span = high - low or 1
    coords = []
    for index, (_, value) in enumerate(rows):
        x = 18 + index * 284 / (len(rows) - 1)
        y = 62 - (value - low) / span * 44
        coords.append((x, y))
    line = ' '.join('%.1f,%.1f' % point for point in coords)
    first, last = rows[0], rows[-1]
    dots = ''.join('<circle cx="%.1f" cy="%.1f" r="2.5" fill="#fff" stroke="#111" stroke-width="1.6"/>'
                   % coords[index] for index in (0, -1))
    return (
        '<svg class="coal-chart" viewBox="0 0 320 82" preserveAspectRatio="none" role="img" '
        'aria-label="秦皇岛Q5500动力煤近期走势"><title>秦皇岛Q5500动力煤近期走势</title>'
        '<line x1="18" y1="18" x2="302" y2="18" stroke="#eee"/>'
        '<line x1="18" y1="40" x2="302" y2="40" stroke="#eee"/>'
        '<line x1="18" y1="62" x2="302" y2="62" stroke="#eee"/>'
        '<polyline points="%s" fill="none" stroke="#111" stroke-width="2" stroke-linejoin="round"/>%s'
        '<text x="18" y="78" font-size="9" fill="#888">%s</text>'
        '<text x="302" y="78" font-size="9" fill="#888" text-anchor="end">%s</text>'
        '<text x="302" y="15" font-size="9" fill="#888" text-anchor="end">%.0f / %.0f 元/吨</text></svg>'
        % (line, dots, esc(first[0][5:]), esc(last[0][5:]), low, high)
    )


def _render_archive_verbose(brief):
    end = brief['date']
    comm = brief['commodities']
    stocks = brief['stocks']

    # 统计
    n_fin = sum(1 for s in stocks for a in s['ann'] if a['cat'] == '财报')
    n_major = sum(1 for s in stocks for a in s['ann'] if a['cat'] == '重大事项')
    n_rep = sum(len(s['reports']) for s in stocks)
    n_news = len(brief.get('news', []))
    recent_ann = sum(1 for s in stocks for a in s['ann'] if a['date'] >= (datetime.strptime(end, '%Y-%m-%d') - timedelta(days=7)).strftime('%Y-%m-%d'))

    cards = (
        '<div class="card"><div class="k">近7日公告</div><div class="v">%d</div></div>'
        '<div class="card"><div class="k">财报/业绩</div><div class="v">%d</div></div>'
        '<div class="card"><div class="k">机构研报(180日)</div><div class="v">%d</div></div>'
        '<div class="card"><div class="k">相关要闻</div><div class="v">%d</div></div>'
        % (recent_ann, n_fin, n_rep, n_news)
    )

    # 商品表
    crows = []
    for c in comm:
        if c.get('price'):
            crows.append(
                '<tr><td>%s <span style="color:#a0a0a0;font-size:11px">%s</span></td>'
                '<td>%.3f</td><td class="%s">%s</td><td class="%s">%s</td>'
                '<td class="%s">%s</td><td>%.0f%%</td><td>%s</td></tr>'
                % (esc(c['name']), esc(c['sym']) + (' · ' + esc(c['data_date']) if c.get('data_date') else ''), c['price'],
                   'up' if c['day'] > 0 else 'down', _num(c['day'], '%'),
                   'up' if c['week'] > 0 else 'down', _num(c['week'], '%'),
                   'up' if c['month'] > 0 else 'down', _num(c['month'], '%'),
                   c['rank'], esc(c['trend'])))
    ctable = ('<div class="tbl-wrap"><table><thead><tr><th>品种</th><th>现价</th><th>日涨跌</th>'
              '<th>周涨跌</th><th>月涨跌</th><th>3月分位</th><th>趋势</th></tr></thead><tbody>%s</tbody></table></div>'
              % '\n'.join(crows)) if crows else '<p class="empty">商品数据暂不可用</p>'

    # 秦皇岛动力煤现货基准（公开摘要，不冒充实时或期货行情）
    coal = brief.get('qinhuangdao_coal') or {}
    if coal.get('price'):
        coal_block = (
            '<div class="coal-spot"><div class="coal-hd"><b>秦皇岛Q5500动力煤</b>'
            '<span>%s · %s</span></div><div class="coal-price">%s <small>元/吨</small></div>'
            '<p class="coal-summary">%s</p><p class="tip">现货报价非实时行情，不同机构口径可能略有差异；'
            '此处不计算3月分位和MA20。<a href="%s" target="_blank">查看来源</a></p></div>'
            % (esc(coal.get('date')), esc(coal.get('source')), ('%.2f' % coal['price']).rstrip('0').rstrip('.'),
               esc(coal.get('summary')), esc(coal.get('url'))))
    elif coal.get('error'):
        coal_block = '<p class="empty">秦皇岛Q5500煤价暂不可用：%s</p>' % esc(coal['error'])
    else:
        coal_block = ''

    # 个股公告 + 研报
    stock_blocks = []
    for s in stocks:
        parts = []
        # 财报/重大事项/其他公告，近30天，最多6条
        anns = [a for a in s['ann'] if a['date'] >= (datetime.strptime(end, '%Y-%m-%d') - timedelta(days=30)).strftime('%Y-%m-%d')][:6]
        if anns:
            for a in anns:
                cls = 'fin' if a['cat'] == '财报' else ('major' if a['cat'] == '重大事项' else '')
                tag = '<span class="tag %s">%s</span>' % (cls, a['cat']) if cls else ''
                summary_html = ('<div class="summary">重点：%s</div>' % esc(a.get('summary'))) if a.get('summary') else ''
                parts.append('<div class="item"><span class="meta">%s</span>%s<a href="%s" target="_blank">%s</a>%s</div>'
                             % (esc(a['date']), tag, esc(a['url']), esc(a['title']), summary_html))
        else:
            parts.append('<div class="empty">近30日无公告</div>')
        # 研报
        if s['reports']:
            parts.append('<div class="item" style="border-top:1px dashed #ddd;margin-top:6px;padding-top:8px"><b style="font-size:12px">机构研报</b></div>')
            for r in s['reports']:
                eps = ('EPS %s' % r['eps']) if r['eps'] else ''
                aim = (' 目标价 %s' % r['aim']) if r['aim'] else ''
                summary_html = ('<div class="summary">要点：%s</div>' % esc(r.get('summary'))) if r.get('summary') else ''
                parts.append('<div class="item"><span class="meta">%s</span><span class="tag">%s</span>'
                             '<a href="%s" target="_blank">%s</a><span style="font-size:11px;color:#999"> · %s %s%s</span>%s</div>'
                             % (esc(r['date']), esc(r['org']), esc(r['url']), esc(r['title']),
                                esc(r['rating']), esc(eps), esc(aim), summary_html))
        n_a = len([a for a in s['ann'] if a['date'] >= (datetime.strptime(end, '%Y-%m-%d') - timedelta(days=30)).strftime('%Y-%m-%d')])
        stock_blocks.append(
            '<div class="stock"><div class="hd"><div><b>%s</b><span class="code">%s</span></div>'
            '<div class="cnt">公告 %d · 研报 %d</div></div>%s</div>'
            % (esc(s['name']), esc(s['code']), n_a, len(s['reports']), '\n'.join(parts)))

    # 要闻
    news_html = []
    for n in brief.get('news', []):
        kws = ''.join('<span class="kw">%s</span>' % esc(k) for k in n['matched'][:3])
        link = ('<a href="%s" target="_blank">%s</a>' % (esc(n['url']), esc(n['title']))) if n['url'] else esc(n['title'])
        summary_html = ('<div class="summary">摘要：%s</div>' % esc(n.get('summary'))) if n.get('summary') else ''
        news_html.append('<div class="news"><span class="t">%s</span>%s%s%s</div>' % (esc(n['time']), link, kws, summary_html))
    news_block = '\n'.join(news_html) if news_html else '<p class="empty">暂无匹配要闻</p>'

    err = ''
    if brief.get('errors'):
        err = '<p class="empty">数据警告：%s</p>' % esc('；'.join(brief['errors']))

    html = '''<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta http-equiv="Cache-Control" content="no-cache, no-store, must-revalidate">
<meta http-equiv="Pragma" content="no-cache">
<meta http-equiv="Expires" content="0">
<meta name="apple-mobile-web-app-capable" content="yes">
<title>每日投资信息简报 %s</title><style>%s</style></head>
<body><div class="wrap">
<header>
  <div class="kicker">Daily Investment Brief</div>
  <h1>每日投资信息简报</h1>
  <div class="sub">%s · 生成于 %s &nbsp;·&nbsp; 覆盖 9 只跟踪标的</div>
</header>

%s

<h2><span class="n">01</span>大宗商品与煤炭行情</h2>
<p class="tip">涨跌用符号表示（▲涨 / ▼跌）。分位为近 3 个月价格分位，趋势基于 MA20。煤炭板块指数为股票指数，秦皇岛Q5500为现货煤价基准。</p>
%s
%s

<h2><span class="n">02</span>个股公告与机构研报</h2>
<p class="tip">公告取近 30 日（财报/重大事项优先标注），研报取近 180 日最近 3 篇；每条自动抽取金额、比例、结论等重要信息。点击标题查看原文。</p>
%s

<h2><span class="n">03</span>市场要闻</h2>
<p class="tip">东方财富 7×24 快讯，按持仓标的与大宗商品关键词筛选（共扫描 %d 条）。</p>
%s
%s

<footer>
白底黑白灰配色 · 公告/研报/快讯：东方财富 · 商品：Yahoo Finance · 煤炭指数：东方财富 · 煤价：Mysteel<br>
研报仅含公开摘要（标题/机构/评级/目标价/EPS），非完整正文；本简报仅供研究参考，不构成投资建议
</footer>
</div></body></html>''' % (esc(end), CSS, esc(end), esc(brief['generated']),
                            cards, ctable, coal_block, '\n'.join(stock_blocks),
                            brief.get('news_total', 0), news_block, err)
    return html


def render(brief):
    """一页式简报：行情 + 5 条公司重点 + 4 条要闻，不堆叠原始公告。"""
    end = brief['date']
    overview = market_overview(brief)
    quotes = []
    for item in brief.get('commodities', []):
        if not item.get('price'):
            continue
        day = item.get('day', 0) or 0
        arrow = '▲' if day > 0 else ('▼' if day < 0 else '—')
        quotes.append(
            '<div class="quote"><span>%s</span><b>%s <small>%s</small></b>'
            '<span>%s %.2f%%%s</span></div>'
            % (esc(item.get('name')), esc(('%.3f' % item['price']).rstrip('0').rstrip('.')),
               esc(item.get('unit')), arrow, abs(day),
               (' · ' + esc(item.get('data_date'))) if item.get('data_date') else '')
        )
    quote_block = '<div class="quotes">%s</div>' % ''.join(quotes)

    coal = brief.get('qinhuangdao_coal') or {}
    if coal.get('price'):
        coal_summary = compact_summary(coal.get('summary', ''), max_chars=110)
        coal_block = (
            '<div class="coal-spot"><div class="coal-hd"><b>秦皇岛Q5500动力煤</b>'
            '<span>%s · 现货报价</span></div><div class="coal-price">%s <small>元/吨</small></div>'
            '%s%s<a href="%s" target="_blank">来源</a></div>'
            % (esc(coal.get('date')), ('%.2f' % coal['price']).rstrip('0').rstrip('.'),
               ('<div class="coal-summary">%s</div>' % esc(coal_summary)) if coal_summary else '',
               render_coal_chart(coal.get('history')), esc(coal.get('url')))
        )
    else:
        coal_block = ''

    company_items = select_company_items(brief, 6)
    company_html = []
    for item in company_items:
        title = esc(item.get('title', ''))
        if item.get('url'):
            title = '<a href="%s" target="_blank">%s</a>' % (esc(item['url']), title)
        summary = '<p>%s</p>' % esc(item['summary']) if item.get('summary') else ''
        meta = (' · ' + esc(item['meta'])) if item.get('meta') else ''
        company_html.append(
            '<div class="brief-item"><div class="item-top"><span class="badge">%s</span>'
            '<b>%s</b><time>%s</time></div><div class="news-title">%s</div>%s%s</div>'
            % (esc(item.get('kind')), esc(item.get('stock')), esc(item.get('date')), title, summary,
               ('<div class="tip">%s</div>' % meta) if meta else '')
        )
    if not company_html:
        company_html.append('<p class="tip">近 30 日暂无需要提示的重要公司事项。</p>')

    report_items = select_reports(brief, 9)
    report_html = []
    for item in report_items:
        title = esc(item.get('title', ''))
        if item.get('url'):
            title = '<a href="%s" target="_blank">%s</a>' % (esc(item['url']), title)
        report_html.append(
            '<div class="report-row"><div class="report-top"><b>%s</b><span>%s</span></div>%s'
            '<div class="meta">%s</div>%s</div>'
            % (esc(item.get('stock', '')), esc(item.get('date', '')), title,
               esc(item.get('meta', '')),
               ('<p>%s</p>' % esc(item['summary'])) if item.get('summary') else '')
        )
    report_block = ('<div class="reports">%s</div>' % ''.join(report_html)) if report_html else '<p class="tip">暂无机构研报。</p>'

    news_items = select_news(brief, 3)
    news_html = []
    for news in news_items:
        title = esc(news.get('title', ''))
        if news.get('url'):
            title = '<a href="%s" target="_blank">%s</a>' % (esc(news['url']), title)
        summary = compact_summary(news.get('summary', ''), news.get('title', ''), 90)
        news_html.append(
            '<div class="brief-item"><div class="item-top"><time>%s</time></div>'
            '<div class="news-title">%s</div>%s</div>'
            % (esc(news.get('time', '')), title,
               ('<p>%s</p>' % esc(summary)) if summary else '')
        )
    if not news_html:
        news_html.append('<p class="tip">暂无匹配要闻。</p>')

    scanned = sum(len(stock.get('ann', [])) for stock in brief.get('stocks', []))
    reports = sum(len(stock.get('reports', [])) for stock in brief.get('stocks', []))
    err = ('<div class="note">数据提示：%s</div>' % esc('；'.join(brief['errors']))) if brief.get('errors') else ''

    return '''<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta http-equiv="Cache-Control" content="no-cache, no-store, must-revalidate">
<meta http-equiv="Pragma" content="no-cache"><meta http-equiv="Expires" content="0">
<meta name="apple-mobile-web-app-capable" content="yes">
<title>每日投资简报 %s</title><style>%s</style></head>
<body><main class="wrap">
<header><div class="kicker">DAILY BRIEF</div><h1>每日投资简报</h1>
<div class="sub">%s · 生成于 %s · 覆盖 9 只跟踪标的</div></header>
%s%s
<h2><span class="n">01</span>公司重点</h2>
<p class="tip">只保留重要事项；每只股票最多一条，点击标题看原文。</p>
%s
<h2><span class="n">02</span>个股研报速览</h2>
<p class="tip">每只股票最新一篇公开研报，保留机构、评级、目标价与一句核心结论。</p>
%s
<h2><span class="n">03</span>市场要闻</h2>
<p class="tip">仅保留与跟踪标的、商品或宏观最相关的快讯。</p>
%s
<div class="note">本期扫描公告 %d 条、机构研报 %d 篇、市场快讯 %d 条；上面为筛选后的简报。</div>
%s
<footer>数据源：东方财富、Yahoo Finance、Mysteel。仅供研究参考，不构成投资建议；不含实盘持仓与交易信号。</footer>
</main></body></html>''' % (
        esc(end), CSS, esc(end), esc(brief.get('generated', '')), quote_block, coal_block,
        ''.join(company_html), report_block, ''.join(news_html), scanned, reports,
        brief.get('news_total', len(brief.get('news', []))), err)


def main():
    end = datetime.now().strftime('%Y-%m-%d')
    if '--end' in sys.argv:
        end = sys.argv[sys.argv.index('--end') + 1]
    force = '--force' in sys.argv
    print('生成每日信息简报: %s' % end)

    jpath = os.path.join(BASE, 'daily_brief_%s.json' % end)
    # 同日缓存复用（--force 强制重抓），避免反复联网触发限流
    if not force and os.path.exists(jpath):
        try:
            brief = _simplify_data(json.load(open(jpath, encoding='utf-8')))
            print('复用当日缓存: %s（加 --force 强制刷新）' % jpath)
            with open(os.path.join(BASE, 'daily_brief_%s.html' % end), 'w', encoding='utf-8') as f:
                f.write(render(brief))
            print('HTML 已重新渲染')
            return 0
        except Exception:
            pass

    brief = build(end)

    hpath = os.path.join(BASE, 'daily_brief_%s.html' % end)
    with open(jpath, 'w', encoding='utf-8') as f:
        json.dump(brief, f, ensure_ascii=False, indent=2)
    with open(hpath, 'w', encoding='utf-8') as f:
        f.write(render(brief))

    n_fin = sum(1 for s in brief['stocks'] for a in s['ann'] if a['cat'] == '财报')
    n_rep = sum(len(s['reports']) for s in brief['stocks'])
    print('HTML: %s' % hpath)
    print('JSON: %s' % jpath)
    print('公告 %d 条(财报 %d) | 研报 %d 篇 | 相关要闻 %d 条 | 商品 %d 项'
          % (sum(len(s['ann']) for s in brief['stocks']), n_fin, n_rep,
             len(brief.get('news', [])), len(brief['commodities'])))
    if brief.get('errors'):
        print('警告: %s' % '；'.join(brief['errors']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
