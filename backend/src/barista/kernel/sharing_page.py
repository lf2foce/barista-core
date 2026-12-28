"""TRANG NGƯỜI NGOÀI THẤY khi mở tài liệu được gửi (ADR 0299): cửa nhập mã, trang đọc, trang hết hiệu lực; kèm thư mời. Chỉ là chữ ⇒ HTML: không đọc DB, không biết quyền.

Một trang tự đủ (kiểu và mã nằm trong trang), không gọi ra ngoài; ảnh trang và tệp tải về đi qua các đường con của chính link."""

import base64
import hashlib
import re
from datetime import date, datetime
from html import escape
from typing import Any

from barista.kernel.clock import shown, zone

CSS = """
:root{--bg:#f1f1ee;--paper:#fff;--ink:#1d1f1e;--soft:#6a6f6c;--line:#dcdcd6;--go:#1f5c4d;--go-ink:#fff;--bad:#a8321f;color-scheme:light dark}
@media(prefers-color-scheme:dark){:root{--bg:#141615;--paper:#1e2120;--ink:#ecefed;--soft:#9aa19d;--line:#343937;--go:#5fbfa5;--go-ink:#0c1a16;--bad:#ff9a85}}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif}
button,input,a.b{font:inherit}h1,p{margin:0}
.b{display:inline-flex;align-items:center;justify-content:center;min-height:46px;padding:0 20px;border:0;border-radius:10px;background:var(--go);color:var(--go-ink);font-weight:600;text-decoration:none;cursor:pointer}
.b.alt{background:transparent;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)}.b:disabled{opacity:.55;cursor:default}
:focus-visible{outline:3px solid color-mix(in srgb,var(--go) 45%,transparent);outline-offset:2px}
.door{min-height:100dvh;display:grid;place-items:center;padding:24px 16px}
.door main{width:100%;max-width:420px;background:var(--paper);border-radius:18px;padding:32px 28px}
.door h1{font-size:23px;line-height:1.25;letter-spacing:-.01em;margin-bottom:10px;text-wrap:balance}
.door p{color:var(--soft)}.door p b{color:var(--ink);font-weight:600}.door form{margin-top:24px;display:grid;gap:12px}.door .b{width:100%}
.door input{width:100%;height:58px;border:1px solid var(--line);border-radius:10px;background:var(--bg);color:var(--ink);text-align:center;font-size:27px;font-variant-numeric:tabular-nums;letter-spacing:.32em;padding-left:.32em}
.say{min-height:24px;margin-top:12px!important;font-size:15px}.say.bad{color:var(--bad)}[hidden]{display:none!important}
.bar{position:sticky;top:0;z-index:2;display:flex;align-items:center;gap:12px;padding:10px max(16px,env(safe-area-inset-left));background:var(--paper);border-bottom:1px solid var(--line)}
.bar div{flex:1;min-width:0}.bar h1{font-size:16px;line-height:1.3;font-weight:650;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.bar p{font-size:13px;color:var(--soft);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.bar .b{min-height:40px;padding:0 16px;font-size:15px;white-space:nowrap}
.doc{max-width:940px;margin:0 auto;padding:20px 12px 56px}.note{max-width:62ch;margin:0 auto 20px;white-space:pre-wrap;color:var(--soft)}
.pg{position:relative;margin:0 auto 14px;background:var(--paper);box-shadow:0 1px 2px rgba(0,0,0,.12);overflow:hidden}
.pg img{display:block;width:100%;height:100%;opacity:0;transition:opacity .18s}.pg img.on{opacity:1}
.only{max-width:420px;margin:12vh auto;text-align:center;color:var(--soft)}.end{text-align:center;color:var(--soft);font-size:13px;margin-top:24px}
@media(max-width:560px){.bar .b.alt:not(#go){display:none}.door main{padding:28px 20px}.doc{padding:10px 0 48px}.note{padding:0 16px}.pg{margin-bottom:8px}}
@media(prefers-reduced-motion:reduce){.pg img{transition:none}}
.on{background:#000;overflow:hidden;cursor:none}.on.mv{cursor:default}.on .bar,.on .note,.on .end,.on .pg{display:none}.on .doc{max-width:none;padding:0}
.on .pg.now{display:block;position:fixed;inset:0;width:auto;margin:0;aspect-ratio:auto!important;background:#000;box-shadow:none;touch-action:pan-y;user-select:none;-webkit-user-select:none}.on .pg.now img{object-fit:contain}
"""
DOOR_JS = """(function(){
var here=location.pathname.replace(/\\/$/,''),ask=document.getElementById('ask'),put=document.getElementById('put'),say=document.getElementById('say'),box=document.getElementById('code'),again=document.getElementById('again'),id='',busy=false,left=0,clock=0;
function tell(t,bad){say.textContent=t;say.className='say'+(bad?' bad':'')}
async function post(path,body){var r;try{r=await fetch(here+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})})}catch(e){throw new Error('Mạng đang yếu, mời thử lại')}var d=await r.json().catch(function(){return{}});if(!r.ok||d.status!=='ok')throw new Error(d.error||d.detail||'Chưa thực hiện được, mời thử lại');return d.output||{}}
function wait(){clearInterval(clock);left=30;again.disabled=true;clock=setInterval(function(){left--;again.textContent=left>0?'Gửi lại mã sau '+left+' giây':'Gửi lại mã';if(left<=0){again.disabled=false;clearInterval(clock)}},1000)}
async function send(b){if(busy)return;busy=true;b.disabled=true;tell('Đang gửi mã…');try{var d=await post('/code');id=d.code_id;ask.hidden=true;put.hidden=false;box.value='';box.focus();tell('Mã đã gửi tới '+d.email+', dùng được trong 10 phút. Chưa thấy thì xem cả thư rác.');wait()}catch(e){tell(e.message,true);b.disabled=false}busy=false}
async function check(){var c=box.value.replace(/\\D/g,'');if(busy||c.length!==6)return;busy=true;tell('Đang mở tài liệu…');try{await post('/check',{code_id:id,code:c});location.reload()}catch(e){tell(e.message,true);box.select();busy=false}}
ask.addEventListener('submit',function(e){e.preventDefault();send(ask.querySelector('button'))});
again.addEventListener('click',function(){send(again)});
put.addEventListener('submit',function(e){e.preventDefault();check()});
box.addEventListener('input',function(){box.value=box.value.replace(/\\D/g,'').slice(0,6);if(box.value.length===6)check()});
})();"""
READ_JS = """(function(){
var here=location.pathname.replace(/\\/$/,'');
function load(f){if(f.dataset.on)return;f.dataset.on='1';var i=new Image();i.alt='Trang '+f.dataset.n;i.decoding='async';i.onload=function(){f.style.aspectRatio=i.naturalWidth+'/'+i.naturalHeight;i.className='on'};i.onerror=function(){i.remove();delete f.dataset.on;if(!f.dataset.again){f.dataset.again='1';setTimeout(function(){load(f)},1500)}};i.src=here+'/page/'+f.dataset.n;f.appendChild(i)}
var seen=new IntersectionObserver(function(es){es.forEach(function(e){if(e.isIntersecting)load(e.target)})},{rootMargin:'1200px 0px'});
var all=[].slice.call(document.querySelectorAll('.pg')),b=document.body,go=document.getElementById('go'),n=0,x0=null,t=0;
all.forEach(function(f){seen.observe(f)});
if(!go)return;
function show(i){all[n].classList.remove('now');n=Math.max(0,Math.min(all.length-1,i));all[n].classList.add('now');load(all[n]);if(all[n+1])load(all[n+1])}
function near(){var best=0,d=1e9;all.forEach(function(f,i){var r=f.getBoundingClientRect(),c=Math.abs(r.top+r.height/2-innerHeight/2);if(c<d){d=c;best=i}});return best}
function open(){var i=near();b.classList.add('on');show(i);var r=document.documentElement.requestFullscreen;if(r)r.call(document.documentElement).catch(function(){})}
function close(){if(!b.classList.contains('on'))return;all[n].classList.remove('now');b.classList.remove('on');if(document.fullscreenElement)document.exitFullscreen();all[n].scrollIntoView({block:'center'})}
go.addEventListener('click',open);
document.addEventListener('fullscreenchange',function(){if(!document.fullscreenElement)close()});
addEventListener('keydown',function(e){var k=e.key;if(!b.classList.contains('on'))return;
if(k==='ArrowRight'||k==='ArrowDown'||k===' '||k==='PageDown'||k==='Enter'){e.preventDefault();show(n+1)}else if(k==='ArrowLeft'||k==='ArrowUp'||k==='PageUp'||k==='Backspace'){e.preventDefault();show(n-1)}else if(k==='Escape')close()});
all.forEach(function(f){f.addEventListener('pointerdown',function(e){x0=e.clientX});f.addEventListener('pointerup',function(e){if(x0===null||!b.classList.contains('on'))return;var d=e.clientX-x0;x0=null;
if(Math.abs(d)>40)show(n+(d<0?1:-1));else if(n===all.length-1&&e.clientX>=innerWidth*.3)close();else show(n+(e.clientX<innerWidth*.3?-1:1))})});
addEventListener('pointermove',function(){b.classList.add('mv');clearTimeout(t);t=setTimeout(function(){b.classList.remove('mv')},1800)});
})();"""
ROBOTS = re.compile(r"bot\b|crawl|spider|preview|facebookexternalhit|whatsapp|telegram|slack|discord|skype|viber|curl|wget|python", re.I)


def _sum(js: str) -> str:
    return f"'sha256-{base64.b64encode(hashlib.sha256(js.encode()).digest()).decode()}'"


HEADERS = {"Content-Security-Policy": f"default-src 'none'; img-src 'self'; connect-src 'self'; style-src 'unsafe-inline'; script-src {_sum(DOOR_JS)} {_sum(READ_JS)}; "
                                      "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
           "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"}


def _html(title: str, body: str, js: str = "", *, cls: str = "", meta: str = "") -> str:
    return (f'<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            f'<meta name="robots" content="noindex,nofollow">{meta}<title>{escape(title)}</title><style>{CSS}</style></head><body class="{cls}">{body}'
            + (f"<script>{js}</script>" if js else "") + "</body></html>")


def closed(why: str) -> str:
    return _html("Link không còn hiệu lực", f"<main><h1>Tài liệu này không mở được nữa</h1><p>{escape(why)}</p></main>", cls="door")


def door(token: str, d: dict[str, Any]) -> str:
    """Trước khi nhập mã: ai gửi, mã đi về hộp thư nào. KHÔNG nói tên tài liệu — người nhặt được link không biết trong đó có gì."""
    return _html(f"{d['company']} gửi bạn một tài liệu", f"""<main><h1>{escape(d['sender'])} gửi bạn một tài liệu</h1>
<p>{escape(d['company'])} gửi riêng cho <b>{escape(d['email'])}</b>. Mời xác nhận đây là email của bạn để mở.</p>
<form id="ask"><button class="b">Gửi mã tới email này</button></form>
<form id="put" hidden><input id="code" inputmode="numeric" autocomplete="one-time-code" maxlength="6" aria-label="Mã 6 số trong email" placeholder="······"><button class="b">Mở tài liệu</button>
<button class="b alt" id="again" type="button">Gửi lại mã</button></form><p class="say" id="say" role="status"></p></main>""", DOOR_JS, cls="door")


def document(token: str, d: dict[str, Any], pages: int, size: tuple[int, int], cover: str = "") -> str:
    w, h = size if size[0] and size[1] else (210, 297)
    until = shown(datetime.fromisoformat(d["until"])).astimezone(zone()).strftime("%d/%m/%Y")
    here = f"/v1/shared/{escape(token)}"
    takes = ""
    if d["take"] != "none" and d["viewable"]:
        takes += f'<a class="b{" alt" if d["original"] else ""}" href="{here}/take/pdf" download>Tải bản xem</a>'
    if d["take"] == "original" and d["original"]:
        takes += f'<a class="b" href="{here}/take/original" download>{"Tải bản sửa được" if d["viewable"] else "Tải về"}</a>'
    note = f'<p class="note">{escape(d["note"])}</p>' if d["note"] else ""
    if pages > 1 and w > h:      # bộ slide: xem từng trang toàn màn hình
        takes = f'<button class="b{" alt" if takes else ""}" id="go" type="button">Trình chiếu</button>' + takes
    if pages:
        body = "".join(f'<div class="pg" data-n="{n}" style="aspect-ratio:{w}/{h}"></div>' for n in range(1, pages + 1))
    elif d["viewable"]:
        body = '<p class="only">Chưa hiện được trang xem. Mời tải lại trang sau ít phút.</p>'
    else:
        body = '<p class="only">Loại tệp này không xem được trên trình duyệt. Mời bấm “Tải về” ở góc trên.</p>'
    meta, end = "", f"Tài liệu gửi riêng cho {escape(d['email'])}, mở được tới hết {until}."
    if d["anyone"]:
        end = f"Mở được tới hết {until}."
        meta = f'<meta property="og:title" content="{escape(d["title"])}"><meta property="og:type" content="article"><meta property="og:description" content="{escape(d["sender"])}, {escape(d["company"])}">'
        if cover:
            meta += f'<meta property="og:image" content="{escape(cover)}"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630"><meta name="twitter:card" content="summary_large_image">'
    return _html(d["title"], f"""<header class="bar"><div><h1>{escape(d['title'])}</h1><p>{escape(d['sender'])}, {escape(d['company'])}</p></div>{takes}</header>
<main class="doc">{note}{body}<p class="end">{end}</p></main>""", READ_JS, meta=meta)


_SYSTEM = (("iPhone", r"iPhone"), ("iPad", r"iPad"), ("Android", r"Android"), ("Mac", r"Macintosh|Mac OS X"), ("Windows", r"Windows"), ("Linux", r"Linux"))
_BROWSER = (("Zalo", r"Zalo"), ("Facebook", r"FBAN|FBAV"), ("Edge", r"Edg/|EdgA|EdgiOS"), ("Cốc Cốc", r"coc_coc"), ("Chrome", r"Chrome/|CriOS"), ("Firefox", r"Firefox/|FxiOS"), ("Safari", r"Safari/"))


def device(agent: str) -> str:
    """"iPhone, Safari" — đủ để người gửi nhận ra, không giữ chuỗi nhận dạng đầy đủ của máy."""
    return ", ".join(n for n in (next((n for n, x in names if re.search(x, agent)), "") for names in (_SYSTEM, _BROWSER)) if n)


def invitation(*, sender: str, company: str, title: str, note: str, url: str, until: date) -> tuple[str, str]:
    """Thư mời: (chữ thuần, HTML). Bảng + kiểu viết thẳng vì trình đọc thư bỏ ``<style>``."""
    day = until.strftime("%d/%m/%Y")
    text = f"{sender} ({company}) gửi bạn tài liệu “{title}”.\n\n" + (f"{note}\n\n" if note else "") + (
        f"Mở tài liệu: {url}\n\nLần đầu mở trên mỗi máy, hệ thống gửi một mã 6 số vào chính email này. Link mở được tới hết {day}.")
    font = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
    said = f'<tr><td style="padding:0 32px 20px;color:#4b514e;font-size:16px;line-height:1.55;">{escape(note).replace(chr(10), "<br>")}</td></tr>' if note else ""
    html = f"""<!doctype html><html lang="vi"><body style="margin:0;padding:0;background:#f1f1ee;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f1f1ee;font-family:{font};"><tr><td align="center" style="padding:32px 16px;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:480px;background:#ffffff;border-radius:18px;">
<tr><td style="padding:32px 32px 6px;color:#6a6f6c;font-size:15px;line-height:1.5;">{escape(sender)}, {escape(company)} gửi bạn</td></tr>
<tr><td style="padding:0 32px 18px;color:#1d1f1e;font-size:22px;line-height:1.3;font-weight:600;">{escape(title)}</td></tr>{said}
<tr><td style="padding:0 32px 22px;"><a href="{escape(url)}" style="display:inline-block;background:#1f5c4d;color:#ffffff;text-decoration:none;font-weight:600;font-size:16px;padding:13px 24px;border-radius:10px;">Mở tài liệu</a></td></tr>
<tr><td style="padding:0 32px 32px;color:#6a6f6c;font-size:14px;line-height:1.55;">Lần đầu mở trên mỗi máy, hệ thống gửi một mã 6 số vào chính email này. Link mở được tới hết {day}.</td></tr>
</table></td></tr></table></body></html>"""
    return text, html
