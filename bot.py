import os, json, urllib.request, time, threading
TOKEN=os.getenv('TELEGRAM_BOT_TOKEN','')
OWNER=os.getenv('TELEGRAM_OWNER_ID','')
def api(method, **data):
    req=urllib.request.Request('https://api.telegram.org/bot'+TOKEN+'/'+method, json.dumps(data).encode(), {'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=35) as r: return json.load(r)['result']
def send(chat,text):
    return api('sendMessage',chat_id=chat,text=text[:4000])
def notify(message):
    if TOKEN and OWNER:
        try: send(OWNER, 'ТЕСТ SILVA\n'+message['event']+'\n№ '+message['order']+'\nСума: '+str(message['total'])+' грн\nДоставка: '+message['delivery'])
        except Exception: print('Telegram delivery failed',flush=True)
def run():
    offset=0
    while True:
        try:
            for u in api('getUpdates',offset=offset,timeout=20,allowed_updates=['message']):
                offset=u['update_id']+1
                m=u.get('message',{}); chat=m.get('chat',{}); uid=str(m.get('from',{}).get('id',''))
                if chat.get('type')!='private': continue
                cmd=m.get('text','').split(' ')[0].split('@')[0]
                if cmd=='/start' or cmd=='/help':
                    send(chat['id'],'SILVA BUSINESS — тестовий режим\n/shop — каталог\n/help — допомога'+ ('\n/orders — тестові заявки\n/stats — статистика' if uid==OWNER else ''))
                elif cmd=='/shop': send(chat['id'],os.getenv('PUBLIC_URL','Каталог ще не опубліковано'))
                elif cmd in ('/orders','/stats','/paid','/shipping','/pickup') and uid==OWNER:
                    from app import db
                    with db() as c: rows=[json.loads(r['data']) for r in c.execute('SELECT data FROM orders')]
                    if cmd=='/stats': send(chat['id'],f'Тестові заявки: {len(rows)}. Реальних оплат: 0')
                    else: send(chat['id'],'\n'.join(f"{o['id'][:8]} · {o['status']} · {o['total']} грн" for o in rows[-10:]) or 'Заявок немає')
                else: send(chat['id'],'Команда недоступна. /help')
        except Exception: time.sleep(5)
def start():
    if TOKEN and OWNER: threading.Thread(target=run,daemon=True).start()
