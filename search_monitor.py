import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import urllib.error
import urllib.parse
import urllib.request

STATE = pathlib.Path("state/search-monitor.json")
TZ = dt.timezone(dt.timedelta(hours=8))
today = dt.datetime.now(TZ).date()
FILM = re.compile(r"复仇者联盟\s*[:：]?\s*[5５五]|复联\s*[5５五]|毁灭之日|Avengers\s*[:：]?\s*Doomsday", re.I)
CINEMA = re.compile(r"上海影城\s*[（(·\- ]?\s*SHO|上海影城\s*[（(]?\s*新华路|上海影城(?!\s*[一二三四五六七八九十]店)", re.I)
TICKET = re.compile(r"已开票|正式开票|正式预售|预售开启|预售开[始启]|开启预售|开放购票|已开启售票|选座购票|购票入口|购票链接|已开放售票|现已开售|已开售|抢票开始|开票时间")
NEG = re.compile(r"尚未开票|暂未开票|还未开票|未开启预售|尚未开启预售|尚未开售|暂未开售")

def post(url, data, headers, label):
    try:
        req = urllib.request.Request(url, data=data, headers=headers)
        with urllib.request.urlopen(req, timeout=45) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{label} HTTP {e.code}") from None
    except Exception:
        raise SystemExit(f"{label} network or response error") from None

def clean_url(raw):
    try:
        p = urllib.parse.urlsplit(str(raw))
        if p.scheme != "https" or not p.hostname or p.username or p.password:
            return ""
        query = urllib.parse.urlencode([(k,v) for k,v in urllib.parse.parse_qsl(p.query, keep_blank_values=True) if not k.lower().startswith("utm_") and k.lower() not in {"fbclid","gclid"}])
        return urllib.parse.urlunsplit((p.scheme,p.netloc,p.path,query,""))
    except ValueError:
        return ""

def main():
    if not dt.date(2026,11,30) <= today <= dt.date(2026,12,18):
        print("Outside configured monitoring period; no API calls.")
        return
    key = os.getenv("TAVILY_API_KEY")
    sendkey = os.getenv("SERVERCHAN_SENDKEY")
    if not key or not sendkey:
        raise SystemExit("Missing repository secret.")
    state = json.loads(STATE.read_text()) if STATE.exists() else {"seen": [], "day": "", "pushes": 0}
    if state["day"] != str(today):
        state.update(day=str(today), pushes=0)
    payload = {"query": '"上海影城" "复联5" OR "复仇者联盟5" 毁灭之日 SHO 开票 预售 购票 排片 观影团',
               "search_depth":"basic","topic":"general","max_results":15,
               "include_answer":False,"include_raw_content":False,"auto_parameters":False}
    result = post("https://api.tavily.com/search",json.dumps(payload,ensure_ascii=False).encode(),{"Authorization":"Bearer "+key,"Content-Type":"application/json"},"Tavily")
    rows = result.get("results")
    if not isinstance(rows,list):
        raise SystemExit("Unexpected Tavily response.")
    seen = set(state["seen"])
    candidates = {}
    for row in rows:
        url = clean_url(row.get("url",""))
        if not url:
            continue
        title = str(row.get("title",""))
        content = str(row.get("content",""))
        combined = title + "\n" + content
        if not FILM.search(combined):
            continue
        for hit in CINEMA.finditer(combined):
            window = combined[max(0,hit.start()-180):hit.end()+180]
            if not TICKET.search(window) or NEG.search(window):
                continue
            digest = hashlib.sha256(url.encode()).hexdigest()
            if digest not in seen:
                candidates[digest] = (title, url, " ".join(window.split())[:220])
            break
    print(f"Search returned {len(rows)} results; {len(candidates)} new candidate links. No real-time inventory check.")
    if not candidates:
        print("No new matching leads; silence does not imply no tickets.")
        return
    if state["pushes"] >= 3:
        print("Daily notification safety limit reached; new leads not marked as sent.")
        return
    batch = list(candidates.items())[:5]
    lines = ["上海影城 SHO / 复仇者联盟5", "搜索发现可能相关的开票线索，可能为观影团或历史消息，未核实实时可售座位。请打开原文确认。"]
    for _,(title,url,window) in batch:
        lines.extend(["", "来源："+ " ".join(title.split())[:160], "摘要："+window, "链接："+url])
    data = urllib.parse.urlencode({"title":"复联5 SHO：发现开票线索（待核实）","desp":"\n\n".join(lines)}).encode()
    res = post("https://sctapi.ftqq.com/"+sendkey+".send",data,{"Content-Type":"application/x-www-form-urlencoded"},"ServerChan")
    if res.get("code") != 0:
        raise SystemExit("ServerChan rejected push; check quota and channel.")
    seen.update(k for k,_ in batch)
    state["seen"] = sorted(seen)
    state["pushes"] += 1
    STATE.parent.mkdir(parents=True,exist_ok=True)
    STATE.write_text(json.dumps(state,ensure_ascii=False,indent=2)+"\n")
    print("Candidate notification accepted; state updated.")

if __name__ == "__main__":
    main()
