# -*- coding: utf-8 -*-
"""概念主动搜索：让概念网络自己"搜"而不是等投喂。
按 concepts 列表逐概念调用 Tavily 搜索，抓取正文、过滤噪声，存入 corpus_search/。
用法:
  python fetch_by_search.py                      # 默认抽 12 个概念
  python fetch_by_search.py --concepts 40        # 抽 40 个概念
  python fetch_by_search.py --per-concept 3      # 每概念最多 3 条
  python fetch_by_search.py --all                # 全部概念都搜（慢，慎用）
"""
import sys, os, re, time, random, hashlib, argparse, json
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import requests
from bs4 import BeautifulSoup

# 密钥只从环境变量读，不写死在代码里（历史上硬编码过一次，那把 key 作废/需轮换）
#   临时（当前窗口）：$env:TAVILY_KEY="tvly-..."
#   永久（当前用户）：setx TAVILY_KEY "tvly-..."
TAVILY_KEY = os.environ.get("TAVILY_KEY", "").strip()
TAVILY_URL = "https://api.tavily.com/search"
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
OUT = "corpus_search"
os.makedirs(OUT, exist_ok=True)
HISTORY_FILE = "search_history.json"   # 概念 -> 已抓 url 列表（跨运行去重）

CONCEPT_FILE = "concepts_balanced.txt"
LOTTERY_WORDS = ["双色球","大乐透","开奖","彩民","中奖","兑奖","投注","竞彩","胜负彩",
                 "福彩","体彩","奖池","头奖","红球","蓝球","荐彩","预测","跟单","倍投",
                 "排列三","排列五","摇奖","足彩","奖号","彩票","走势图","和值","胆码"]
# 页脚/模板噪声词：正文里出现 >=3 个即认为不是正经文章
FOOTER_WORDS = ["举报","邮箱","粉丝","财经","资讯","视频","小时","官方","微信","欢迎",
                "军事","不是","而是","版权","联系电话","责任编辑","广告","免责声明",
                "投稿","APP下载","扫描二维码","关注公众号","新浪","搜狐","网易","腾讯"]

def is_lottery_heavy(text):
    return sum(1 for w in LOTTERY_WORDS if w in text) >= 3

def is_footer_heavy(text):
    return sum(1 for w in FOOTER_WORDS if w in text) >= 4

def extract_article(html):
    soup = BeautifulSoup(html, "lxml")
    node = soup.select_one("#artibody, div.article, .post_body, article, .article-content")
    if node:
        paras = [p.get_text(" ", strip=True) for p in node.find_all("p")]
        text = "\n".join(p for p in paras if len(p) > 10)
        if len(text) > 300:
            return text
    paras = [p.get_text(" ", strip=True) for p in soup.find_all("p") if len(p.get_text(" ", strip=True)) > 40]
    text = "\n".join(paras)
    return text if len(text) > 300 else ""

def tavily_search(query, max_results=4):
    if not TAVILY_KEY:
        print("    [!] 未配置 TAVILY_KEY，跳过搜索")
        return []
    try:
        r = requests.post(TAVILY_URL, json={
            "api_key": TAVILY_KEY,
            "query": query + " 新闻",
            "search_depth": "basic",
            "topic": "news",
            "max_results": max_results,
            "include_answer": False,
            "include_raw_content": False,
        }, timeout=20, headers={"Authorization": f"Bearer {TAVILY_KEY}"})
        if r.status_code != 200:
            print(f"    [!] Tavily HTTP {r.status_code}: {r.text[:100]}")
            return []
        data = r.json()
        return [{"title": it.get("title", ""), "url": it.get("url", ""),
                 "content": it.get("content", "")} for it in data.get("results", [])]
    except Exception as e:
        print(f"    [!] 搜索异常 {query!r}: {repr(e)[:80]}")
        return []

def norm_title(t):
    return re.sub(r"[\s，。！？、,.!?\-—_|()（）【】\[\]]+", "", t)[:40]

def save_article(concept, url, text, src):
    m = hashlib.md5((concept + url).encode("utf-8")).hexdigest()[:12]
    fn = os.path.join(OUT, f"{m}.txt")
    with open(fn, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"    [OK] {src} 存 {fn} ({len(text)}字)")

def load_curious_list(path="curious_list.txt"):
    """读情绪引擎生成的好奇清单，作为主动搜索的概念源"""
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [ln.strip() for ln in f if ln.strip()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--curious", action="store_true", help="优先搜索 curious_list.txt 里的概念")

    ap.add_argument("--concepts", type=int, default=12, help="本次搜索的概念数")
    ap.add_argument("--per-concept", type=int, default=3, help="每概念最多抓取条数")
    ap.add_argument("--all", action="store_true", help="搜全部概念")
    ap.add_argument("--concept-file", default=CONCEPT_FILE)
    args = ap.parse_args()

    if not TAVILY_KEY:
        print("[!] 没找到 TAVILY_KEY 环境变量，搜索眼调不了 Tavily API。")
        print('    临时（当前 PowerShell 窗口）：$env:TAVILY_KEY="tvly-你的key"')
        print('    永久（当前用户，重开终端生效）：setx TAVILY_KEY "tvly-你的key"')
        print("    申请 / 轮换 key：https://app.tavily.com")
        sys.exit(2)

    concepts = []
    if args.curious:
        concepts = load_curious_list()
        if concepts:
            print(f"好奇模式：从 curious_list.txt 载入 {len(concepts)} 个好奇概念")
    if not concepts:
        with open(args.concept_file, encoding="utf-8") as f:
            concepts = [ln.strip() for ln in f if ln.strip()]
    # 跨运行历史：概念 -> 已抓 url（search_history.json 持久化，避免重复重抓）
    history = {}
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, encoding="utf-8") as f:
                history = json.load(f)
        except Exception:
            history = {}
    seen_urls = set()
    for urls in history.values():
        seen_urls.update(urls)
    # 也看一下 balanced 语料里的 url hash 避免重复（文件名都是 doc-xxx）
    if os.path.isdir("corpus_balanced"):
        for fn in os.listdir("corpus_balanced"):
            if fn.endswith(".txt"):
                seen_urls.add(fn[:-4])

    pool = concepts
    if not args.all:
        random.seed(20260817)
        pool = random.sample(concepts, min(args.concepts, len(concepts)))

    total_saved = 0
    for i, c in enumerate(pool, 1):
        print(f"[{i}/{len(pool)}] 搜索概念: {c}")
        done_urls = set(history.get(c, []))
        if len(done_urls) >= args.per_concept:
            print(f"    [skip] 该概念已搜过 {len(done_urls)} 条，跳过")
            continue
        results = tavily_search(c, max_results=args.per_concept * 2)
        got = 0
        for it in results:
            if got >= args.per_concept:
                break
            url = it["url"].strip()
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            text = ""
            src = "WEB"
            # 先试抓原网页正文
            try:
                r = requests.get(url, timeout=15, headers=H)
                r.encoding = "utf-8"
                text = extract_article(r.text)
            except Exception:
                pass
            if len(text) < 300:
                # 用 Tavily 自带摘要兜底
                text = it.get("content", "")
                src = "TAVILY"
            if len(text) < 300:
                continue
            if is_lottery_heavy(text) or is_footer_heavy(text):
                continue
            # 与 corpus_balanced 现有正文做标题级去重（跳过：正文首行相同）
            first_line = text.strip().splitlines()[0][:40]
            dup = False
            if not os.path.isdir("corpus_balanced"):
                dup = False
            for fn in (os.listdir("corpus_balanced") if os.path.isdir("corpus_balanced") else []):
                if fn.endswith(".txt"):
                    try:
                        with open(os.path.join("corpus_balanced", fn), encoding="utf-8", errors="ignore") as f:
                            if f.readline().strip()[:40] == first_line:
                                dup = True
                                break
                    except Exception:
                        pass
            if dup:
                continue
            save_article(c, url, text, src)
            got += 1
            total_saved += 1
            history.setdefault(c, []).append(url)
            time.sleep(0.4)
        time.sleep(0.8)

    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=1)
    print(f"\n完成：本次共保存 {total_saved} 篇到 {OUT}/（历史已记录到 {HISTORY_FILE}）")

if __name__ == "__main__":
    main()
