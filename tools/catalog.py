"""Build the team's standalone, offline directory. No web access during rendering."""
import csv
import json
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1] / "docs"


def read(name):
    with (DOCS / name).open(encoding="utf-8-sig", newline="") as src:
        return list(csv.DictReader(src))


items = []
readme = {r["list"]:r["readme_url"] for r in read("sources.csv")}
for row in read("landscape.csv"):
    key = row["Код"]
    items.append([key,row["Название"],row["Тема"],readme.get(key) or row["Источник"],
                  row["Проверка"], row["Применение"], row["Статус"]])
for row in read("hackathons.csv"):
    key = row["Код"]
    items.append([key,row["Проект из брифа"],row["Конкурс"],row["Использованный источник"]
                  or row["URL из брифа"], row["Материал для обзора"],
                  row["Предложение для своего стенда"], "Идея для стенда"])
assert len(items) == len({r[0] for r in items}) == 300
page = """<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>WALL-E · Источники и идеи</title>
<style>
:root{color-scheme:dark;background:#0a1019;color:#e9f1ff;font:15px/1.55 system-ui,sans-serif}
*{box-sizing:border-box}body{max-width:1150px;margin:auto;padding:40px 22px}
h1{font-size:clamp(24px,4vw,38px);margin:10px 0;line-height:1.25}
header b,a,.used{color:#5ee4ca}a{text-decoration:none}a:hover{text-decoration:underline}
p,small,span{color:#a5b5cb}p{max-width:840px}
nav{display:flex;flex-wrap:wrap;gap:10px;position:sticky;top:0;background:#0a1019;padding:14px 0}
input,select,button{font:inherit;color:#dce8f6;background:#14202f;border:1px solid #2c4059;padding:10px 14px;border-radius:8px}
input{flex:1;min-width:190px}select{max-width:100%}button{cursor:pointer}
article{display:grid;grid-template-columns:70px 1fr 1.3fr;gap:17px;padding:22px 10px;border-top:1px solid #24354a}
article:hover{background:#101a28}small,span{display:block;font-size:13px;margin-top:6px}
article div{overflow-wrap:anywhere}code{font-size:14px;color:#8bbafa}
@media(max-width:650px){article{grid-template-columns:1fr;gap:5px}nav{position:relative}}
</style>
<header><b>WALL-E · SECURITHON</b><h1>300 источников для разработки</h1>
<p>В каталоге собраны идеи из двух обсуждений и выводы команды по открытым материалам. Отметка «В прототипе» обозначает собственную адаптацию принципа. Полноценный аудит и запуск чужих систем не проводились.</p></header>
<nav>
<input id="q" type="search" placeholder="Например, получатель, граф, заявка" aria-label="Поиск">
<select id="group" aria-label="Раздел"><option value="">Все разделы</option><option value="R">GitHub</option><option value="W">Публикации и продукты</option><option value="H">Хакатоны</option></select>
<select id="theme" aria-label="Тема"><option value="">Все темы</option></select>
<button id="used" aria-pressed="false">В прототипе</button></nav>
<p id="total"></p><main></main>
<script>
const items=DATA_PLACEHOLDER
const get=id=>document.getElementById(id)
const el=(tag,text)=>{const node=document.createElement(tag);node.textContent=text;return node}
const theme=get('theme'),group=get('group'),used=get('used'),q=get('q')
for(const k of Array.from(new Set(items.map(a=>a[2]))).sort())theme.append(new Option(k,k))
function render(){
 const part=items.filter(i=>i[0].startsWith(group.value)&&(!theme.value||theme.value===i[2])&&
 (used.ariaPressed!=='true'||i[6]==='В прототипе')&&i.join(' ').toLowerCase().includes(q.value.toLowerCase().trim()))
 get('total').textContent='Найдено '+part.length+' из 300'
 const main=document.querySelector('main')
 main.replaceChildren()
 for(const [id,name,topic,url,checked,idea,status] of part){
  const row=el('article',''),title=el('div',''),link=el('a',name+' ↗'),body=el('div',idea)
  if(url.startsWith('https://'))link.href=url
  link.target='_blank';link.rel='noopener noreferrer'
  title.append(link,el('small',topic+' · '+checked))
  const flag=el('span',status); if(status==='В прототипе')flag.className='used'
  body.append(flag);row.append(el('code',id),title,body);main.append(row)
 }
}
used.onclick=()=>{used.ariaPressed=used.ariaPressed==='true'?'false':'true';used.classList.toggle('used');render()}
q.oninput=group.onchange=theme.onchange=render
render()
</script></html>"""
(DOCS / "catalog.html").write_text(page.replace("DATA_PLACEHOLDER",
    json.dumps(items, ensure_ascii=False).replace("<", r"\u003c")), encoding="utf8")
