import bot
import os, sqlite3, json, secrets, html, hmac, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
ROOT=Path(__file__).parent; DB=Path(os.environ.get('SILVA_DB',str(ROOT/'store.sqlite'))); TOKEN=os.environ.get('SILVA_TEST_PASSWORD') or secrets.token_urlsafe(24)
BRIDGE_KEY=os.getenv('SILVA_ORDER_BRIDGE_KEY','').strip()
SITE_BYPASS_TOKEN=os.getenv('SILVA_SITE_BYPASS_TOKEN','').strip()
def db():
 c=sqlite3.connect(DB); c.row_factory=sqlite3.Row; return c
def init():
 with db() as c:
  c.executescript('CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY, data TEXT); CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY, data TEXT); CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY, data TEXT);')
  c.execute('INSERT OR IGNORE INTO products VALUES(2611,?)',(json.dumps(dict(id=2611,name='Підлітковий зимовий костюм',price=999,colors='Сірий,Чорний',sizes='146–152,158–164,168–172',photo='photo3.jpg',stock='Уточнюйте у продавця',video='',description='Фліс полар',active=True)),))
def notify(c,o,event):
 message=dict(event=event,order=o['id'],total=o['total'],delivery=o['delivery'],address=o['address'] or 'Самовивіз: 7 КМ, 5 майданчик, магазин №23',items=o['items'],customer=o.get('customer',''),phone=o.get('phone',''),type=o.get('type',''),comment=o.get('comment',''),test=True)
 c.execute('INSERT INTO notifications(data) VALUES(?)',(json.dumps(message,ensure_ascii=False),))
 return bot.notify(message)
def telegram_orders():
 if BRIDGE_KEY and SITE_BYPASS_TOKEN:
  try:
   url=bot.SHOP_URL.rstrip('/')+'/api/internal/orders'
   headers={'X-Silva-Bridge-Key':BRIDGE_KEY,'OAI-Sites-Authorization':'Bearer '+SITE_BYPASS_TOKEN}
   request=urllib.request.Request(url,headers=headers)
   with urllib.request.urlopen(request,timeout=12) as response:
    result=json.load(response)
   if isinstance(result.get('orders'),list): return list(reversed(result['orders']))
  except Exception:
   print('SILVA: private order archive unavailable; using bot cache',flush=True)
 with db() as c: return [json.loads(row['data']) for row in c.execute('SELECT data FROM orders')]
class H(BaseHTTPRequestHandler):
 def reply(self,obj,status=200):
  b=json.dumps(obj,ensure_ascii=False).encode(); self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(b)
 def auth(self): return hmac.compare_digest(self.headers.get('Authorization',''), 'Bearer '+TOKEN)
 def do_GET(self):
  path=urlparse(self.path).path
  if path=='/health': return self.reply({'ok':True,'service':'silva-business-bot'})
  if path.startswith('/api/track/'):
   with db() as c: r=c.execute('SELECT data FROM orders WHERE id=?',(path.rsplit('/',1)[-1],)).fetchone()
   if not r: return self.reply({'error':'Заявку не знайдено'},404)
   o=json.loads(r['data']); return self.reply({k:o[k] for k in ('id','status','total','ttn','paid')})
  if path=='/api/notifications':
   if not self.auth(): return self.reply({'error':'Доступ заборонено'},403)
   with db() as c: return self.reply([json.loads(r['data']) for r in c.execute('SELECT data FROM notifications ORDER BY id DESC')])
  if path in ['/api/products','/api/orders','/api/admin/products']:
   if path!='/api/products' and not self.auth(): return self.reply({'error':'Доступ заборонено'},403)
   with db() as c: rows=[json.loads(r['data']) for r in c.execute('SELECT data FROM '+('orders' if path.endswith('orders') else 'products'))]
   return self.reply([r for r in rows if r.get('active',True)] if path=='/api/products' else rows)
  f=ROOT/({'/':'index.html','/admin':'admin.html'}.get(path,path.lstrip('/')))
  if f.parent!=ROOT or f.suffix not in ['.html','.jpg','.js','.css'] or not f.is_file(): return self.send_error(404)
  self.send_response(200); self.send_header('Content-Type',{'.html':'text/html; charset=utf-8','.jpg':'image/jpeg','.js':'text/javascript; charset=utf-8','.css':'text/css'}[f.suffix]); self.end_headers(); self.wfile.write(f.read_bytes())
 def do_POST(self):
  if urlparse(self.path).path=='/telegram/webhook':
   if not bot.verify_webhook(self.headers.get('X-Telegram-Bot-Api-Secret-Token','')): return self.reply({'error':'Доступ заборонено'},403)
   try:
    n=int(self.headers.get('Content-Length',0)); assert 0<n<=200000
    update=json.loads(self.rfile.read(n))
    if not isinstance(update,dict): return self.reply({'error':'Невірний запит'},400)
    bot.handle_update(update,telegram_orders)
    return self.reply({'ok':True})
   except Exception:
    print('SILVA Telegram: update handling failed',flush=True)
    return self.reply({'error':'Не вдалося обробити повідомлення'},500)
  if urlparse(self.path).path=='/api/site-order':
   if not BRIDGE_KEY or not hmac.compare_digest(self.headers.get('X-Silva-Bridge-Key',''),BRIDGE_KEY):
    return self.reply({'error':'Доступ заборонено'},403)
   try:
    n=int(self.headers.get('Content-Length',0))
    if not 0<n<=30000: return self.reply({'error':'Завеликий запит'},413)
    data=json.loads(self.rfile.read(n)); o=data.get('order')
    if not isinstance(o,dict) or not o.get('test') or not isinstance(o.get('items'),list) or not o.get('id'):
     return self.reply({'error':'Некоректна заявка'},400)
    with db() as c:
     existing=c.execute('SELECT data FROM orders WHERE id=?',(str(o['id']),)).fetchone()
     if existing: return self.reply({'ok':True,'duplicate':True})
     if not o.get('customer') or not o.get('phone') or not o.get('delivery'):
      return self.reply({'error':'Не вказано покупця чи доставку'},400)
     delivered=notify(c,o,'Нова тестова заявка із сайту')
     if not delivered: return self.reply({'error':'Telegram не підтвердив повідомлення'},502)
     c.execute('INSERT INTO orders VALUES(?,?)',(str(o['id']),json.dumps(o,ensure_ascii=False)))
    return self.reply({'ok':True,'notified':delivered})
   except Exception:
    print('SILVA: site order bridge failed',flush=True)
    return self.reply({'error':'Помилка передачі заявки'},500)
  try:
   n=int(self.headers.get('Content-Length',0)); assert 0<n<8000000; d=json.loads(self.rfile.read(n)); path=self.path
   with db() as c:
    if path=='/api/order':
     assert d['payment'] in ['card','apple','google','pickup','cod']; assert d['items'] and len(d['items'])<=30
     items=[]
     for x in d['items']:
      r=c.execute('SELECT data FROM products WHERE id=?',(int(x['id']),)).fetchone(); p=json.loads(r['data']); q=int(x['qty']); assert p['active'] and 1<=q<=99 and x['color'] in p['colors'].split(',') and x['size'] in p['sizes'].split(','); items.append(dict(id=p['id'],name=p['name'],price=p['price'],qty=q,color=x['color'],size=x['size']))
     assert d.get('delivery') in ['Нова пошта','Нова пошта — кур’єр','Укрпошта','Самовивіз']; assert d['payment']!='pickup' or d['delivery']=='Самовивіз'
     assert d.get('address','').strip() or d['delivery']=='Самовивіз'
     o=dict(id=secrets.token_hex(16),items=items,total=sum(x['price']*x['qty'] for x in items),payment=d['payment'],status='Очікує підтвердження наявності',ttn='',paid=False,delivery=d.get('delivery',''),type=d.get('type','Роздріб'),address='Тестова адреса' if d.get('delivery')!='Самовивіз' else '',customer='Тестовий покупець',channels=[x for x in d.get('channels',[]) if x in ['email','sms','telegram','page']]); c.execute('INSERT INTO orders VALUES(?,?)',(o['id'],json.dumps(o))); notify(c,o,'Нова тестова заявка'); return self.reply(o)
    if not self.auth(): return self.reply({'error':'Доступ заборонено'},403)
    if path=='/api/product':
     assert int(d['id'])>0 and 0<int(d['price'])<1000000 and d['name'] and d['colors'] and d['sizes']; d['id']=int(d['id']); d['price']=int(d['price']); c.execute('INSERT OR REPLACE INTO products VALUES(?,?)',(d['id'],json.dumps(d))); return self.reply({'ok':True})
    if path=='/api/status':
     r=c.execute('SELECT data FROM orders WHERE id=?',(d['id'],)).fetchone(); o=json.loads(r['data']); assert d['status'] in ['Очікує підтвердження наявності','Підтверджено','Тестова оплата підтверджена','Відправлено','Отримано','Скасовано']; assert d['status']!='Тестова оплата підтверджена' or o['status']=='Підтверджено'
     o.update(status=d['status'],ttn=str(d.get('ttn',''))[:100]);
     if o['status'] in ['Підтверджено','Тестова оплата підтверджена']: notify(c,o,o['status']);
     c.execute('UPDATE orders SET data=? WHERE id=?',(json.dumps(o),o['id'])); return self.reply({'ok':True})
   return self.reply({'error':'Невідомий запит'},404)
  except Exception: return self.reply({'error':'Перевірте введені дані'},400)
if __name__=='__main__':
 init(); server=ThreadingHTTPServer(('0.0.0.0',int(os.getenv('PORT','8000'))),H); bot.start(); print('SILVA test server',flush=True); server.serve_forever()
