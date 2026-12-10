"""ResearchDesk. Python 3.10+, standard library only. Run: python app.py."""
import argparse, csv, hashlib, hmac, io, json, os, re, secrets, sqlite3, time, webbrowser
from datetime import date
from decimal import Decimal, InvalidOperation
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from config import CONFIG, RELATIONS
import features, sys

ROOT=Path(__file__).resolve().parent
DB=Path(os.environ.get('RESEARCHDESK_DB',ROOT/'data'/'research.db'))
class Connection(sqlite3.Connection):
    def __exit__(self,*args):
        try:return super().__exit__(*args)
        finally:self.close()
def connect():
    c=sqlite3.connect(DB,timeout=15,factory=Connection); c.row_factory=sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON'); return c
def password_hash(password,salt=None):
    salt=salt or secrets.token_hex(16)
    return salt+':'+hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),260000).hex()
def verify(password,encoded):
    return hmac.compare_digest(password_hash(password,encoded.split(':')[0]),encoded)
def init_db(demo=False):
    DB.parent.mkdir(parents=True,exist_ok=True)
    with connect() as c:
        c.executescript((ROOT/'schema.sql').read_text('utf-8'))
        if not c.execute('SELECT 1 FROM users').fetchone():
            for username,name,role in [('admin','Администратор','admin'),('research','Ответственный за науку','editor'),('viewer','Заведующий кафедрой','viewer')]:
                c.execute('INSERT INTO users(username,password_hash,name,role) VALUES(?,?,?,?)',(username,password_hash('Demo2026!'),name,role))
        if demo and not c.execute('SELECT 1 FROM employees').fetchone():
            from seed import seed
            seed(c)
    features.migrate(sys.modules[__name__],demo)
def audit(c,user,action,entity,id=None,details=''):
    c.execute('INSERT INTO audit(username,action,entity,record_id,details) VALUES(?,?,?,?,?)',(user,action,entity,id,details))
def rows(c,entity):
    result=[dict(x) for x in c.execute(f'SELECT * FROM {entity} ORDER BY id DESC')]
    if entity in RELATIONS:
        field,table,fk=RELATIONS[entity]
        mapping={}
        for x in c.execute(f'SELECT * FROM {table}'): mapping.setdefault(x[fk],[]).append(x['employee_id'])
        for r in result:r[field]=mapping.get(r['id'],[])
    for r in result:
        r.pop('password_hash',None)
        if entity=='grants':r['amount']=format(Decimal(r['amount_minor'])/100,'.2f')
    return features.enrich(c,entity,result)
def validate(entity,data,id=None):
    if not isinstance(data,dict):raise ValueError('Ожидается JSON-объект')
    out={}; relation=[]
    for field in CONFIG[entity]['fields']:
        key=field['key']; value=data.get(key); kind=field['type']
        if kind=='password' and not value and id:continue
        if kind=='multi':
            if not isinstance(value,list) or any(type(v)!=int or v<1 for v in value):raise ValueError(field['label']+': выберите записи из списка')
            relation=list(dict.fromkeys(value))
            if field['required'] and not relation:raise ValueError(field['label']+': нужен хотя бы один участник')
            continue
        value=str(value if value is not None else '').strip()
        if field['required'] and not value:raise ValueError(field['label']+': обязательное поле')
        if len(value)> (4000 if kind=='textarea' else 500):raise ValueError(field['label']+': слишком длинное значение')
        if kind=='select' and value not in field['options']:raise ValueError(field['label']+': недопустимое значение')
        if kind=='ref' and not field['required'] and not value:
            out[key]=None;continue
        if kind in ('year','ref'):
            try:value=int(value)
            except ValueError:raise ValueError(field['label']+': требуется целое число')
            if kind=='year' and not 1900<=value<=2100:raise ValueError('Год должен быть от 1900 до 2100')
        if kind=='date':
            try: value=date.fromisoformat(value).isoformat()
            except ValueError:raise ValueError(field['label']+': неверная дата')
        if kind=='money':
            try:
                amount=Decimal(value.replace(',','.'))
                if not amount.is_finite() or amount<0 or amount>Decimal('999999999999.99') or amount.as_tuple().exponent < -2:raise ValueError('Сумма: от 0 до 999999999999.99, до двух знаков после запятой')
                out['amount_minor']=int(amount*100)
            except InvalidOperation:raise ValueError('Некорректная сумма')
            continue
        if kind=='email' and value and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',value):raise ValueError('Некорректный Email')
        if key=='doi':
            value=re.sub(r'^https?://(dx\.)?doi.org/','',value,flags=re.I).lower()
            if value and not re.fullmatch(r'10\.\d{4,9}/\S+',value):raise ValueError('DOI должен иметь вид 10.1234/identifier')
            value=value or None
        if kind=='password':
            if len(value)<8:raise ValueError('Пароль должен содержать не менее 8 символов')
            out['password_hash']=password_hash(value);continue
        if key=='username' and not re.fullmatch('[a-zA-Z0-9_.-]{3,40}',value):raise ValueError('Логин: 3–40 латинских букв, цифры, _, . или -')
        out[key]=value
    if entity=='projects' and out['end_date']<out['start_date']:raise ValueError('Дата завершения раньше начала')
    return out,relation
def save(c,entity,data,user,id=None):
    values,relation=validate(entity,data,id)
    if id and not c.execute(f'SELECT 1 FROM {entity} WHERE id=?',(id,)).fetchone():raise LookupError('Запись не найдена')
    if entity=='users' and id:
        old=c.execute('SELECT * FROM users WHERE id=?',(id,)).fetchone()
        if old['role']=='admin' and old['active'] and (values['role']!='admin' or values['active']=='0'):
            if c.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1").fetchone()[0]<=1:raise ValueError('Нельзя отключить последнего администратора')
    if entity=='users' and values['role']=='teacher' and not values.get('employee_id'):raise ValueError('Для преподавателя укажите связь с сотрудником')
    cols=list(values)
    if id:c.execute(f'UPDATE {entity} SET '+','.join(k+'=?' for k in cols)+' WHERE id=?',list(values.values())+[id])
    else:id=c.execute(f'INSERT INTO {entity}('+','.join(cols)+') VALUES('+','.join('?' for _ in cols)+')',list(values.values())).lastrowid
    if entity in RELATIONS:
        field,table,fk=RELATIONS[entity]
        c.execute(f'DELETE FROM {table} WHERE {fk}=?',(id,))
        c.executemany(f'INSERT INTO {table}({fk},employee_id) VALUES(?,?)',[(id,x) for x in relation])
    if entity=='users':c.execute('DELETE FROM sessions WHERE user_id=?',(id,))
    audit(c,user,'save',entity,id,json.dumps({k:v for k,v in values.items() if k!='password_hash'},ensure_ascii=False))
    return id
def selected(r,entity,year,employee):
    if year:
        if entity=='projects':
            if not (r['start_date']<=f'{year}-12-31' and r['end_date']>=f'{year}-01-01'):return False
        elif str(r.get('year',r.get('date','')[:4]))!=str(year):return False
    if employee:
        ids=r.get('authors',r.get('participants',r.get('members',[])))
        if employee not in ids and r.get('leader_id')!=employee and r.get('supervisor_id')!=employee:return False
    return True
def report(c,year,employee=None):
    data={e:rows(c,e) for e in CONFIG if e!='users'}
    for entity in features.SCIENTIFIC:
        data[entity]=[r for r in data[entity] if r['review']['state']=='approved']
    if employee:
        project_ids={r['id'] for r in data['projects'] if selected(r,'projects',None,employee)}
        for entity in features.SCIENTIFIC:
            data[entity]=[r for r in data[entity] if (r['project_id'] in project_ids if entity=='grants' else selected(r,entity,None,employee))]
        data['employees']=[r for r in data['employees'] if r['id']==employee]
    pubs=[r for r in data['publications'] if selected(r,'publications',year,None) and r['status']=='Опубликована']
    conf=[r for r in data['conferences'] if selected(r,'conferences',year,None)]
    proj=[r for r in data['projects'] if selected(r,'projects',year,None)]
    pats=[r for r in data['patents'] if selected(r,'patents',year,None) and r['status']!='Заявка']
    sup=[r for r in data['supervision'] if selected(r,'supervision',year,None)]
    grants=[r for r in data['grants'] if selected(r,'grants',year,None) and r['status'] in ('Получен','Одобрен')]
    funding={}
    for r in grants:funding[r['currency']]=funding.get(r['currency'],0)+r['amount_minor']
    people=[]
    for e in data['employees']:
        id=e['id']; people.append(dict(name=e['name'],publications=sum(id in r['authors'] for r in pubs),conferences=sum(id in r['participants'] for r in conf),projects=sum(id==r['leader_id'] or id in r['members'] for r in proj),patents=sum(id in r['authors'] for r in pats),supervision=sum(id==r['supervisor_id'] for r in sup)))
    return dict(year=year,publications=len(pubs),conferences=len(conf),projects=len(proj),patents=len(pats),supervision=len(sup),grants=len(grants),funding={k:format(Decimal(v)/100,'.2f') for k,v in funding.items()},employees=sorted(people,key=lambda r:(-r['publications'],r['name'])))

class Handler(BaseHTTPRequestHandler):
    server_version='ResearchDesk/2.0'
    def log_message(self,fmt,*args):pass
    def send(self,status,data,ctype='application/json; charset=utf-8',headers=None):
        body=(json.dumps(data,ensure_ascii=False).encode() if ctype.startswith('application/json') else data)
        self.send_response(status);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('X-Frame-Options','DENY');self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        for k,v in (headers or {}).items():self.send_header(k,v)
        self.end_headers();self.wfile.write(body)
    def body(self):
        length=int(self.headers.get('Content-Length',0))
        if length<0 or length>7_000_000:raise ValueError('Слишком большой запрос')
        data=json.loads(self.rfile.read(length) or b'{}')
        if not isinstance(data,dict):raise ValueError('Ожидается JSON-объект')
        return data
    def session(self,c):
        cookie=SimpleCookie();cookie.load(self.headers.get('Cookie','')); token=cookie.get('session')
        if not token:return None
        return c.execute('SELECT users.*,sessions.csrf,sessions.token FROM sessions JOIN users ON users.id=sessions.user_id WHERE token=? AND expires>? AND active=1',(token.value,time.time())).fetchone()
    def do_GET(self):self.dispatch('GET')
    def do_POST(self):self.dispatch('POST')
    def do_PUT(self):self.dispatch('PUT')
    def do_DELETE(self):self.dispatch('DELETE')
    def dispatch(self,method):
        try:
            parsed=urlsplit(self.path); path=parsed.path; query={k:v[0] for k,v in parse_qs(parsed.query).items()}
            host=self.headers.get('Host','')
            if host not in (f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}'):return self.send(403,{'error':'Недопустимый Host'})
            if method!='GET' and self.headers.get('Origin') and self.headers['Origin'] not in (f'http://127.0.0.1:{self.server.server_port}',f'http://localhost:{self.server.server_port}'):return self.send(403,{'error':'Недопустимый Origin'})
            if path in ('/','/app.js','/features.js','/style.css') and method=='GET':
                file={'/':'index.html','/app.js':'app.js','/features.js':'features.js','/style.css':'style.css'}[path]
                return self.send(200,(ROOT/'static'/file).read_bytes(),{'index.html':'text/html; charset=utf-8','app.js':'text/javascript; charset=utf-8','features.js':'text/javascript; charset=utf-8','style.css':'text/css; charset=utf-8'}[file])
            with connect() as c:
                if path=='/api/login' and method=='POST':
                    d=self.body(); username=str(d.get('username','')); now=time.time()
                    failures=self.server.failures.get(self.client_address[0],[]);failures=[t for t in failures if now-t<60]
                    self.server.failures[self.client_address[0]]=failures
                    if len(failures)>=10:return self.send(429,{'error':'Слишком много попыток. Подождите минуту'})
                    user=c.execute('SELECT * FROM users WHERE username=? AND active=1',(username,)).fetchone()
                    if not user or not verify(str(d.get('password','')),user['password_hash']):
                        failures.append(now);return self.send(401,{'error':'Неверный логин или пароль'})
                    token=secrets.token_urlsafe(32); csrf=secrets.token_urlsafe(32)
                    c.execute('DELETE FROM sessions WHERE expires<?',(now,));c.execute('INSERT INTO sessions VALUES(?,?,?,?)',(token,user['id'],csrf,now+28800))
                    audit(c,username,'login','users',user['id']);c.commit();return self.send(200,{'ok':True},headers={'Set-Cookie':f'session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800'})
                user=self.session(c)
                if not user:return self.send(401,{'error':'Войдите в систему'})
                if method!='GET' and not hmac.compare_digest(self.headers.get('X-CSRF-Token',''),user['csrf']):return self.send(403,{'error':'Недействительный CSRF-токен'})
                if path=='/api/me':return self.send(200,dict(id=user['id'],name=user['name'],username=user['username'],role=user['role'],employee_id=user['employee_id'],csrf=user['csrf']))
                if path=='/api/logout' and method=='POST':
                    c.execute('DELETE FROM sessions WHERE token=?',(user['token'],));c.commit();return self.send(200,{'ok':True},headers={'Set-Cookie':'session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0'})
                if path=='/api/password' and method=='POST':
                    d=self.body()
                    if not verify(str(d.get('old','')),user['password_hash']):raise ValueError('Текущий пароль неверен')
                    new=str(d.get('new',''))
                    if not 8<=len(new)<=128:raise ValueError('Пароль должен содержать от 8 до 128 символов')
                    c.execute('UPDATE users SET password_hash=? WHERE id=?',(password_hash(new),user['id']));c.execute('DELETE FROM sessions WHERE user_id=?',(user['id'],));audit(c,user['username'],'password','users',user['id']);c.commit();return self.send(200,{'ok':True})
                if path=='/api/config' and method=='GET':return self.send(200,{k:v for k,v in CONFIG.items() if k!='users' or user['role']=='admin'})
                if path=='/api/audit' and method=='GET':
                    if user['role']!='admin':return self.send(403,{'error':'Только администратор'})
                    return self.send(200,[dict(r) for r in c.execute('SELECT * FROM audit ORDER BY id DESC LIMIT 500')])
                if path=='/api/backup' and method=='GET':
                    if user['role']!='admin':return self.send(403,{'error':'Только администратор'})
                    import tempfile
                    with tempfile.TemporaryDirectory() as tmp:
                        p=Path(tmp)/'backup.db'
                        with sqlite3.connect(p,factory=Connection) as dest:c.backup(dest);dest.execute('DELETE FROM sessions');dest.commit()
                        return self.send(200,p.read_bytes(),'application/octet-stream',{'Content-Disposition':'attachment; filename="research-backup.db"'})
                if features.route(self,c,sys.modules[__name__],user,path,method,query):return
                year=query.get('year')
                if year:
                    year=int(year)
                    if not 1900<=year<=2100:raise ValueError('Недопустимый год')
                employee=int(query['employee']) if query.get('employee') else None
                if path=='/api/report' and method=='GET':return self.send(200,features.scoped_report(c,sys.modules[__name__],user,year))
                if path=='/api/report.csv' and method=='GET':
                    r=features.scoped_report(c,sys.modules[__name__],user,year); table=[['Отчет за год',year or 'Все годы'],['Показатель','Значение']]+[[k,r[k]] for k in ('publications','conferences','projects','patents','supervision','grants')]+[['Финансирование '+k,v] for k,v in r['funding'].items()]+[[],['Преподаватель','Публикации','Конференции','Проекты','Патенты','Руководство']]+[list(e.values()) for e in r['employees']]
                    return self.csv(table,'report.csv')
                match=re.fullmatch(r'/api/(employees|publications|conferences|projects|grants|patents|supervision|users)(?:/(\d+))?(\.csv)?',path)
                if not match:return self.send(404,{'error':'Не найдено'})
                entity,id,export=match.groups();id=int(id) if id else None
                if entity=='users' and user['role']!='admin':return self.send(403,{'error':'Только администратор'})
                if method=='GET':
                    data=features.visible(c,sys.modules[__name__],user,entity,rows(c,entity))
                    if id:data=[r for r in data if r['id']==id]
                    if entity not in ('employees','users'):
                        project_ids={r['id'] for r in rows(c,'projects') if selected(r,'projects',None,employee)}
                        data=[r for r in data if selected(r,entity,year,employee if entity!='grants' else None) and (entity!='grants' or not employee or r['project_id'] in project_ids)]
                    search=query.get('q','').casefold();status=query.get('status','')
                    data=[r for r in data if search in ' '.join(str(v) for v in r.values()).casefold() and (not status or r.get('status')==status)]
                    if export:
                        fields=[f for f in CONFIG[entity]['fields'] if f['type']!='password'];refs={e:{r['id']:r.get('name',r.get('title','')) for r in rows(c,e)} for e in ('employees','projects')}
                        def display(r,f):
                            v=r.get(f['key'],'')
                            if f['type']=='multi':return ', '.join(refs[f['ref']].get(x,str(x)) for x in v)
                            if f['type']=='ref':return refs[f['ref']].get(v,str(v))
                            return v
                        return self.csv([['ID']+[f['label'] for f in fields]]+[[r['id']]+[display(r,f) for f in fields] for r in data],entity+'.csv')
                    return self.send(200,data)
                if user['role']=='viewer':return self.send(403,{'error':'Роль наблюдателя: только чтение'})
                if method=='POST' and not id or method=='PUT' and id:
                    data=self.body();features.before_save(c,sys.modules[__name__],user,entity,data,id)
                    id=save(c,entity,data,user['username'],id);features.after_save(c,user,entity,id);c.commit();return self.send(200,{'id':id})
                if method=='DELETE' and id:
                    if entity in features.SCIENTIFIC:features.access(c,sys.modules[__name__],user,entity,id,True)
                    elif user['role']=='teacher':raise PermissionError('Справочники ведет ответственный')
                    if entity=='users':raise ValueError('Учетные записи отключаются через редактирование')
                    if not c.execute(f'DELETE FROM {entity} WHERE id=?',(id,)).rowcount:raise LookupError('Запись не найдена')
                    audit(c,user['username'],'delete',entity,id);c.commit();return self.send(200,{'ok':True})
                return self.send(405,{'error':'Метод не поддерживается'})
        except sqlite3.IntegrityError as e:
            self.send(409,{'error':'Запись связана с другими данными или нарушена уникальность DOI / номера / логина. Проверьте связи и дубликаты.'})
        except PermissionError as e:self.send(403,{'error':str(e)})
        except LookupError as e:self.send(404,{'error':str(e)})
        except (ValueError,TypeError) as e:self.send(400,{'error':str(e)})
        except Exception:
            import traceback;traceback.print_exc();self.send(500,{'error':'Внутренняя ошибка. Подробности в консоли сервера'})
    def csv(self,table,name):
        buf=io.StringIO();writer=csv.writer(buf,delimiter=';')
        for row in table:writer.writerow(["'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v for v in row])
        self.send(200,buf.getvalue().encode('utf-8-sig'),'text/csv; charset=utf-8',{'Content-Disposition':f'attachment; filename="{name}"'})
def make_server(port=8765):
    server=ThreadingHTTPServer(('127.0.0.1',port),Handler);server.failures={};return server
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=8765);p.add_argument('--empty',action='store_true',help='Do not seed demonstration records');p.add_argument('--no-browser',action='store_true');args=p.parse_args()
    init_db(not args.empty);server=make_server(args.port)
    url=f'http://127.0.0.1:{args.port}';print('ResearchDesk:',url,'\nStop: Ctrl+C')
    if not args.no_browser:webbrowser.open(url)
    try:server.serve_forever()
    except KeyboardInterrupt:server.server_close()
