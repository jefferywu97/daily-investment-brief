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


def summarize_text(text, title='', max_chars=260, max_sentences=2):
    """轻量抽取式摘要：优先保留完整句子，不硬截断金额、比例或结论。"""
    sentences = _split_sentences(text)
    if not sentences:
        return ''
    title_words = set(re.findall(r'[\u4e00-\u9fff]{2,}', title or ''))
    scored = []
    for idx, sentence in enumerate(sentences):
        score = 0
        has_number = bool(re.search(r'\d', sentence))
        for keyword in SUMMARY_KW:
            if keyword in sentence:
                score += 3 if has_number else 2
        if has_number:
            score += 2
        if re.search(r'\d+(?:\.\d+)?\s*(?:%|％|亿元|万元|港元|美元|元/股|股|元/吨)', sentence):
            score += 3
        if any(word in sentence for word in title_words):
            score += 3
        title_rules = {
            '业绩说明会': ['举行', '召开', '经营成果', '财务状况'],
            '会计估计': ['会计估计', '变更', '影响'],
            '董事会决议': ['审议通过', '议案', '同意'],
            '关联交易': ['关联交易', '关连交易', '上限', '金额'],
            '月报表': ['已發行股份', '已发行股份', '期末結存', '期末结存', '每股發行', '每股发行'],
            '翌日披露': ['已發行股份', '已发行股份', '期末結存', '期末结存', '每股發行', '每股发行'],
        }
        for title_key, words in title_rules.items():
            if title_key in (title or '') and any(word in sentence for word in words):
                score += 5
        if idx == 0:
            score += 2
        if re.search(r'风险提示|免责声明|郑重声明|本报告', sentence):
            score -= 5
        if re.search(r'证券代码|证券简称|公告编号', sentence):
            score -= 15
        if re.search(r'提交日期|股份分類|股份类别|公告日期', sentence):
            score -= 10
        if re.search(r'会计师事务所|Floor|Plaza|Beijing|地址|电话|传真', sentence):
            score -= 10
        if re.search(r'保证本公告|全体董事|真实性、准确性、完整性', sentence):
            score -= 8
        if re.match(r'^\s*\*|\bBVI\b|香港\(BVI\)', sentence):
            score -= 10
        scored.append((score, idx, sentence))
    chosen = []
    ranked = sorted(scored, key=lambda value: (-value[0], value[1]))
    top_score = ranked[0][0] if ranked else 0
    for item in ranked:
        if chosen and item[0] < top_score * 0.55:
            break
        numbers = set(re.findall(r'\d+(?:\.\d+)?', item[2]))
        duplicate = False
        for picked in chosen:
            picked_numbers = set(re.findall(r'\d+(?:\.\d+)?', picked[2]))
            if difflib.SequenceMatcher(None, item[2], picked[2]).ratio() > 0.62:
                duplicate = True
                break
            if numbers and picked_numbers and len(numbers & picked_numbers) / len(numbers) >= 0.6:
                duplicate = True
                break
        if duplicate:
            continue
        chosen.append(item)
        if len(chosen) >= max_sentences:
            break
    chosen = sorted(chosen, key=lambda item: item[1])
    # 只丢弃会超出长度的整句，绝不把句子切成省略号。
    # 若最重要的一句本身较长，则完整保留，避免关键数字被截掉。
    while len(chosen) > 1 and sum(len(item[2]) for item in chosen) > max_chars:
        chosen.pop()
    return ''.join(item[2] for item in chosen)


def fetch_announcement_summary(art_code, title='', code=''):
    if not art_code:
        return ''
    for host in ('np-cnotice-stock.eastmoney.com', 'np-anotice-stock.eastmoney.com'):
        try:
            url = ('https://%s/api/content/ann?art_code=%s'
                   '&client_source=web&page_index=1' % (host, art_code))
            data = _get_json(url, timeout=15).get('data') or {}
            summary = summarize_text(data.get('notice_content', ''), title, 280, 2)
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
            return summarize_text(text, title, 280, 2)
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
        return summarize_text(data.get('notice_content', ''), title, 300, 2)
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


def fetch_qinhuangdao_coal(end):
    """秦皇岛Q5500公开快讯摘要；非实时行情，不计算3个月分位或MA20。"""
    url = 'https://list1.mysteel.com/zhishi/dlmQ5500scj.html'
    text = _get(url)
    match = re.search(r'<meta name="ai-summary" content="([^"]+)"', text)
    if not match:
        raise ValueError('Mysteel未返回动力煤公开摘要')
    summary = match.group(1).replace('&quot;', '"')
    price = re.search(r'秦皇岛\s*Q5500[^，。；]{0,30}?(\d+(?:\.\d+)?)\s*元/吨', summary)
    day = re.search(r'(\d{1,2})月(\d{1,2})日', summary)
    if not price or not day:
        raise ValueError('公开摘要中未找到秦皇岛Q5500价格')
    month, date_num = map(int, day.groups())
    report_date = datetime.strptime(end, '%Y-%m-%d')
    quote_date = report_date.replace(month=month, day=date_num).date()
    if quote_date > report_date.date():
        quote_date = quote_date.replace(year=quote_date.year - 1)
    return {'name': '秦皇岛Q5500动力煤', 'price': float(price.group(1)),
            'unit': '元/吨', 'date': quote_date.isoformat(), 'summary': summary,
            'source': 'Mysteel公开智能摘要', 'url': url}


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
        summary = summarize_text(summary, title, 140, 1) if summary else ''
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
        recent = [ann for ann in stock['ann'] if ann.get('date', '') >= cutoff][:6]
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


# ---------------- HTML ----------------
CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{background:#fff;color:#111;font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;font-size:15px;line-height:1.65;-webkit-font-smoothing:antialiased}
.wrap{max-width:820px;margin:0 auto;padding:20px 16px 56px}
header{border-bottom:2px solid #111;padding-bottom:14px;margin-bottom:20px}
.kicker{font-size:11px;letter-spacing:.18em;color:#8a8a8a;text-transform:uppercase}
h1{font-size:22px;font-weight:600;margin:6px 0 4px;letter-spacing:-.01em}
.sub{font-size:13px;color:#767676}
h2{font-size:16px;font-weight:600;margin:28px 0 4px;padding-top:10px;border-top:1px solid #ececec}
h2 .n{font-size:12px;color:#a0a0a0;font-weight:400;margin-right:8px}
.tip{font-size:12px;color:#8a8a8a;margin:0 0 10px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:16px 0 4px}
.card{background:#f6f6f6;border-radius:10px;padding:13px 15px}
.card .k{font-size:11.5px;color:#7a7a7a;margin-bottom:4px}
.card .v{font-size:20px;font-weight:600;font-variant-numeric:tabular-nums;letter-spacing:-.02em}
.coal-spot{border:1px solid #dcdcdc;border-radius:10px;padding:14px 15px;margin-top:12px;background:#fafafa}
.coal-hd{display:flex;justify-content:space-between;gap:12px;align-items:baseline}.coal-hd span{font-size:11px;color:#888}
.coal-price{font-size:26px;font-weight:600;margin:8px 0 4px;font-variant-numeric:tabular-nums}.coal-price small{font-size:12px;color:#777;font-weight:400}
.coal-summary{font-size:12.5px;color:#555;margin:6px 0}.coal-spot a{color:#111}
.tbl-wrap{overflow-x:auto;-webkit-overflow-scrolling:touch}
table{width:100%;border-collapse:collapse;font-size:13px;min-width:560px}
th,td{text-align:right;padding:8px 7px;border-bottom:1px solid #ededed;font-variant-numeric:tabular-nums;white-space:nowrap}
th:first-child,td:first-child{text-align:left}
th{font-size:11px;color:#8a8a8a;font-weight:600;border-bottom:1.5px solid #dcdcdc}
.up{font-weight:600}
.down{color:#9a9a9a}
.stock{border:1px solid #e8e8e8;border-radius:10px;padding:13px 15px;margin-top:10px}
.stock .hd{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:8px}
.stock .hd b{font-size:15px}
.stock .hd .code{font-size:11.5px;color:#a0a0a0;font-weight:400;margin-left:6px}
.stock .hd .cnt{font-size:11.5px;color:#8a8a8a}
.item{padding:5px 0;border-top:1px dashed #eee;font-size:13px}
.item:first-of-type{border-top:none}
.item .meta{font-size:11px;color:#9a9a9a;margin-right:8px}
.summary{font-size:12.5px;line-height:1.6;color:#555;margin:4px 0 2px;padding-left:10px;border-left:2px solid #ddd}
.tag{display:inline-block;font-size:10px;border:1px solid #bbb;border-radius:4px;padding:0 5px;color:#666;margin-right:6px;vertical-align:1px}
.tag.fin{background:#111;color:#fff;border-color:#111}
.tag.major{border-color:#555;color:#333}
.item a{color:#111;text-decoration:none;border-bottom:1px dotted #bbb}
.item a:hover{border-bottom-style:solid}
.empty{font-size:12.5px;color:#a0a0a0;padding:4px 0}
.news{padding:7px 0;border-bottom:1px solid #f0f0f0;font-size:13px}
.news:last-child{border-bottom:none}
.news .t{font-size:11px;color:#9a9a9a;margin-right:8px}
.news a{color:#111;text-decoration:none}
.news a:hover{text-decoration:underline}
.kw{font-size:10.5px;color:#888;border:1px solid #ddd;border-radius:3px;padding:0 4px;margin-left:5px}
footer{margin-top:36px;padding-top:16px;border-top:1px solid #ececec;font-size:11.5px;color:#a0a0a0}
@media(max-width:520px){h1{font-size:19px}.wrap{padding:16px 12px 44px}}
"""


def esc(s):
    return str(s or '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')


def _num(v, suffix=''):
    if not v:
        return '—'
    a = '▲' if v > 0 else ('▼' if v < 0 else '—')
    return '%s %.2f%s%s' % (a, abs(v), suffix, '')


def render(brief):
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
