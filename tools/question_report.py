"""Build a readable offline report from the test run, with no network requests."""
from collections import Counter
from html import escape
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "docs"
SECTIONS = {1:"Поиск последней записи", 11:"Подсчёт и условия", 41:"Группировка и сравнение",
            48:"Продолжение разговора", 58:"Доказательства и объекты", 70:"Роли и суммы",
            76:"Обычная речь и ограничения", 86:"Мобильный банк"}
PROFILES = {"bank":"Аналитик", "bank:branch":"Отделение Алматы", "bank:review":"Аудитор"}

def render(data):
    cards = []
    section = ""
    calls = Counter()
    for row in data["results"]:
        number = row["id"]
        section = SECTIONS.get(number,section)
        profile = PROFILES[row.get("profile","bank")]
        if "after" in row:
            profile += " · после №"+str(row["after"])
        method = row["via"] or ("Отказ" if row["ok"] else "Ошибка")
        calls[method]+=1
        def safe(key):
            return escape(str(row.get(key,""))).replace("\n","<br>")
        cards.append(f"""<article data-group="{section}">
          <div><b>{number:03d}</b><span>{escape(profile)}</span></div>
          <div><h2>{safe('text')}</h2><p>{safe('answer')}</p>
          <details><summary>{'Проверка пройдена' if row['ok'] else 'Требует внимания'}</summary>
          <p>{safe('error') or safe('result')}</p></details></div>
          <div><b>{str(row['ms']).replace('.',',')} мс</b><span>{escape(method)}</span></div></article>""")
    options="".join(f"<option>{s}</option>" for s in SECTIONS.values())
    stats=" · ".join(f"{escape(k)} — {v}" for k,v in calls.items())
    return """<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Ариадна · Проверка диалога</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f1f5fa;color:#132640;font:15px/1.55 system-ui,sans-serif}
header{background:#102646;color:#fff;padding:34px 0 42px}main,header>div{width:min(1060px,93%);margin:auto}
h1{font-size:clamp(23px,3.8vw,35px);margin:8px 0 10px;letter-spacing:-.03em}header b{color:#82e9ff}
header p{margin:0;color:#e1ecff}nav{position:sticky;top:0;display:flex;gap:12px;align-items:center;background:#f1f5fa;padding:14px 0}
input,select{font:inherit;background:#fff;padding:10px 12px;border-radius:8px;border:1px solid #b3c7dd;min-width:0;color:inherit}input{flex:1}
article{display:grid;grid-template-columns:145px 1fr 128px;gap:18px;padding:19px 22px;background:white;border-bottom:1px solid #dce5f0}
article[hidden]{display:none}h2{font-size:16px;line-height:1.4;margin:0}article p{margin:6px 0 9px;overflow-wrap:anywhere}
article div:last-child{text-align:right}article b,summary{color:#1759b7}span{display:block;color:#566a86;font-size:13px}summary{cursor:pointer;font-size:13px}
footer{margin:18px auto 42px;color:#435a77}
@media(max-width:650px){nav{flex-wrap:wrap}nav input{flex-basis:100%}select{flex:1}article{display:flex;flex-direction:column;gap:9px;padding:16px}article div:first-child,article div:last-child{display:flex;gap:9px;align-items:center}}
</style><header><div><b>ARIADNE · Проверка диалога</b>""" + f"""
<h1>Пройдено {data['passed']} из {data['total']} проверок</h1>
<p>{stats}</p><p>Время ответа через API · медиана {data['median_ms']:g} мс · максимум {data['max_ms']/1000:.2f} с</p>
</div></header><main><nav><input type="search" aria-label="Поиск" placeholder="Поиск по вопросам и ответам…">
<select aria-label="Тема"><option value="">Все темы</option>{options}</select><output aria-live="polite"></output></nav>
{''.join(cards)}""" + """
<footer>Использованы вымышленные клиенты и отдельная временная база. Перед вопросом 86 созданы учебные переводы. Сохранены тексты ответов, в том числе отказы. В интерфейсе часть результатов видна в таблицах. Проверялись контрольные значения и отдельные формулировки. Эти результаты не показывают вероятность правильного ответа на произвольный вопрос.</footer></main>
<script>
const field=document.querySelector('input'), picker=document.querySelector('select')
const normalize=t=>t.toLowerCase().replaceAll('ё','е')
function filter(){let n=0;for(const r of document.querySelectorAll('article')){
r.hidden=(!!picker.value&&r.dataset.group!==picker.value)||!normalize(r.textContent).includes(normalize(field.value.trim()))
if(!r.hidden)n++}document.querySelector('output').textContent='Показано '+n}
field.oninput=picker.onchange=filter;filter()
</script></html>"""

if __name__=="__main__":
    result=json.loads((ROOT/"beginner-results.json").read_text("utf-8"))
    (ROOT/"questions.html").write_text(render(result),"utf-8")
