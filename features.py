"""Version 2: scoped access, review workflow, evidence, immutable reports, XLSX import.
All mutations share the caller's SQLite transaction. No third-party dependencies.
"""
import base64, hashlib, io, json, re, secrets, sqlite3, time, zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape
from urllib.parse import quote

SCIENTIFIC=('publications','conferences','projects','grants','patents','supervision')
STATES={'draft':'Черновик','submitted':'На проверке','returned':'Возвращено','approved':'Подтверждено'}

def migrate(a,demo):
    with a.connect() as c:
        sql=c.execute("SELECT sql FROM sqlite_master WHERE name='users'").fetchone()[0]
        if 'teacher' not in sql:
            backup=a.DB.with_suffix('.v1-backup.db')
            if not backup.exists():
                with sqlite3.connect(backup,factory=a.Connection) as dest:c.backup(dest)
            c.execute('PRAGMA foreign_keys=OFF')
            c.executescript("""BEGIN;
CREATE TABLE users_new(id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, name TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin','editor','viewer','teacher')), active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)), employee_id INTEGER REFERENCES employees(id) ON DELETE RESTRICT);
INSERT INTO users_new(id,username,password_hash,name,role,active) SELECT id,username,password_hash,name,role,active FROM users;
DROP TABLE users;
ALTER TABLE users_new RENAME TO users;
COMMIT;""")
            c.execute('PRAGMA foreign_keys=ON')
        c.executescript((a.ROOT/'upgrade.sql').read_text('utf-8'))
        # Legacy records are explicitly grandfathered as approved, never silently reset.
        for entity in SCIENTIFIC:
            c.execute(f"INSERT OR IGNORE INTO workflow(entity,record_id,owner_id,state,comment) SELECT ?,id,1,'approved','Перенесено из версии 1' FROM {entity}",(entity,))
            c.executescript(f"CREATE TRIGGER IF NOT EXISTS cleanup_{entity} AFTER DELETE ON {entity} BEGIN DELETE FROM workflow WHERE entity='{entity}' AND record_id=OLD.id; END;")
        if demo and c.execute('SELECT 1 FROM employees WHERE id=1').fetchone():
            c.execute("INSERT OR IGNORE INTO users(username,password_hash,name,role,employee_id) VALUES(?,?,?,'teacher',1)",('teacher',a.password_hash('Demo2026!'),'Иванова Анна Сергеевна'))
        c.execute('PRAGMA user_version=2')
        assert not c.execute('PRAGMA foreign_key_check').fetchall()

def enrich(c,entity,data):
    if entity not in SCIENTIFIC:return data
    workflow={x['record_id']:dict(x) for x in c.execute('SELECT * FROM workflow WHERE entity=?',(entity,))}
    for r in data:r['review']=workflow.get(r['id'],{'state':'draft','version':1,'owner_id':None,'comment':''})
    return data

def related(c,a,user,entity,row):
    if user['role']!='teacher':return True
    if entity=='employees':return True # Public internal directory for coauthor selection.
    if entity not in SCIENTIFIC:return False
    if row.get('review',{}).get('owner_id')==user['id']:return True
    if entity=='grants':
        project=next((r for r in a.rows(c,'projects') if r['id']==row['project_id']),None)
        return bool(project and a.selected(project,'projects',None,user['employee_id']))
    return bool(user['employee_id'] and a.selected(row,entity,None,user['employee_id']))

def visible(c,a,user,entity,data):return [r for r in data if related(c,a,user,entity,r)]

def access(c,a,user,entity,id,write=False):
    if entity not in SCIENTIFIC:raise ValueError('Неизвестный научный раздел')
    row=next((r for r in a.rows(c,entity) if r['id']==id),None)
    if not row:raise LookupError('Запись не найдена')
    if not related(c,a,user,entity,row):raise PermissionError('Нет доступа к чужой записи')
    if write:
        if user['role']=='viewer':raise PermissionError('Только чтение')
        w=row['review']
        if w['state'] in ('submitted','approved') and user['role']=='teacher':raise PermissionError('Сначала верните запись на доработку')
        if user['role']=='teacher' and w['owner_id']!=user['id']:raise PermissionError('Изменять можно только собственные записи')
    return row

def before_save(c,a,user,entity,data,id):
    if user['role']=='teacher':
        if entity not in SCIENTIFIC:raise PermissionError('Справочники ведет ответственный')
        if not user['employee_id']:raise PermissionError('Учетная запись не связана с преподавателем')
        normalized={**data,'review':{}}
        for key in ('leader_id','supervisor_id','project_id'):
            if key in normalized:normalized[key]=int(normalized[key])
        if not related(c,a,user,entity,normalized):raise PermissionError('Укажите себя среди авторов, участников или руководителей')
    if entity in SCIENTIFIC and id:
        row=access(c,a,user,entity,id,True)
        if int(data.get('_version',row['review']['version']))!=row['review']['version']:raise ValueError('Запись изменена другим пользователем. Откройте ее заново')

def after_save(c,user,entity,id):
    if entity in SCIENTIFIC:
        c.execute("INSERT INTO workflow(entity,record_id,owner_id,state) VALUES(?,?,?,'draft') ON CONFLICT(entity,record_id) DO UPDATE SET version=version+1,state='draft',comment='Изменено; требуется повторная проверка'",(entity,id,user['id']))

def scoped_report(c,a,user,year,employee=None):
    if user['role']=='teacher':employee=user['employee_id']
    return a.report(c,year,employee)

def workbook(columns,rows):
    def cell(i,v):
        col='';i+=1
        while i:i,n=divmod(i-1,26);col=chr(65+n)+col
        return f'<c r="{col}{{row}}" t="inlineStr"><is><t xml:space="preserve">{escape(str(v))}</t></is></c>'
    sheet='<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
    for j,row in enumerate([columns]+rows,1):sheet+=f'<row r="{j}">'+''.join(cell(i,v).replace('{row}',str(j)) for i,v in enumerate(row))+'</row>'
    sheet+='</sheetData></worksheet>'
    files={'[Content_Types].xml':'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>',
      '_rels/.rels':'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
      'xl/workbook.xml':'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Импорт" sheetId="1" r:id="rId1"/></sheets></workbook>',
      'xl/_rels/workbook.xml.rels':'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
      'xl/worksheets/sheet1.xml':sheet}
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
        for name,content in files.items():z.writestr(name,content)
    return buf.getvalue()

def parse_xlsx(content):
    ns={'s':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            if len(z.infolist())>100 or sum(i.file_size for i in z.infolist())>20_000_000:raise ValueError('Слишком большой XLSX')
            if any('vbaProject' in n or 'externalLinks/' in n for n in z.namelist()):raise ValueError('Макросы и внешние ссылки не поддерживаются')
            def xml(name):
                b=z.read(name)
                if b'<!DOCTYPE' in b.upper() or b'<!ENTITY' in b.upper():raise ValueError('Недопустимый XML')
                return ET.fromstring(b)
            shared=[]
            if 'xl/sharedStrings.xml' in z.namelist():shared=[''.join(x.itertext()) for x in xml('xl/sharedStrings.xml').findall('s:si',ns)]
            sheet=xml('xl/worksheets/sheet1.xml');result=[]
            for row in sheet.findall('s:sheetData/s:row',ns):
                values={}
                for cell in row.findall('s:c',ns):
                    if cell.find('s:f',ns) is not None:raise ValueError('Формулы не допускаются: вставьте значения')
                    col=re.match('[A-Z]+',cell.get('r','A1')).group();i=0
                    for ch in col:i=i*26+ord(ch)-64
                    if i>40:raise ValueError('Не более 40 столбцов')
                    t=cell.get('t');v=cell.findtext('s:v','',ns)
                    if t=='s':v=shared[int(v)]
                    elif t=='inlineStr':v=''.join(cell.find('s:is',ns).itertext())
                    values[i-1]=v
                if values:result.append([values.get(i,'') for i in range(max(values)+1)])
                if len(result)>201:raise ValueError('Не более 200 записей за импорт')
            return result
    except (zipfile.BadZipFile,KeyError,ET.ParseError,IndexError,AttributeError) as e:raise ValueError('Некорректный XLSX; используйте шаблон') from e

def import_rows(c,a,user,entity,table):
    if not table or len(table)<2:raise ValueError('В книге нет строк данных')
    fields=a.CONFIG[entity]['fields'];keys=[f['key'] for f in fields]
    if table[0]!=keys:raise ValueError('Заголовки должны точно соответствовать шаблону выбранного раздела')
    output=[];seen=set();unique_seen=set()
    existing={str(r['title']).strip().casefold() for r in a.rows(c,entity)}
    for number,values in enumerate(table[1:],2):
        data=dict(zip(keys,values+['']*len(keys)));errors=[];warnings=[]
        try:
            for f in fields:
                if f['type']=='multi':data[f['key']]=[int(x.strip()) for x in str(data[f['key']]).split(',') if x.strip()]
            before_save(c,a,user,entity,data,None)
            normalized,relations=a.validate(entity,data)
            for key in ('doi','number','code'):
                value=normalized.get(key)
                if value:
                    unique=(key,str(value).casefold())
                    if unique in unique_seen:errors.append('Повтор уникального поля '+key+' внутри файла')
                    unique_seen.add(unique)
            c.execute('SAVEPOINT preview')
            try:a.save(c,entity,data,user['username'])
            except sqlite3.IntegrityError:errors.append('Дубликат уникального значения или отсутствующая связанная запись')
            finally:c.execute('ROLLBACK TO preview');c.execute('RELEASE preview')
            title=str(data['title']).strip().casefold()
            if title in existing or title in seen:warnings.append('Возможный дубликат по названию')
            seen.add(title)
        except (ValueError,TypeError,PermissionError) as e:errors.append(str(e))
        output.append(dict(row=number,data=data,errors=errors,warnings=warnings))
    return output

def route(h,c,a,user,path,method,query):
    """Return True iff the response was handled."""
    def send(data,status=200):h.send(status,data);return True
    if path=='/api/trends' and method=='GET':
        start=int(query.get('from',2024));end=int(query.get('to',2026))
        if not 1900<=start<=end<=2100 or end-start>10:raise ValueError('Выберите от 1 до 11 лет в диапазоне 1900–2100')
        employee=int(query['employee']) if query.get('employee') else None
        return send([scoped_report(c,a,user,y,employee) for y in range(start,end+1)])
    if path=='/api/reviews' and method=='GET':
        result=[]
        for entity in SCIENTIFIC:
            for row in visible(c,a,user,entity,a.rows(c,entity)):
                result.append({**row['review'],'entity':entity,'title':row['title']})
                result[-1]['record_id']=row['id']
        return send(result)
    match=re.fullmatch(r'/api/workflow/([a-z]+)/(\d+)',path)
    if match:
        entity,id=match[1],int(match[2]);row=access(c,a,user,entity,id);w=row['review']
        if method=='GET':
            return send(dict(review=w,events=[dict(r) for r in c.execute('SELECT review_events.*,users.name AS actor FROM review_events JOIN users ON users.id=actor_id WHERE workflow_id=? ORDER BY review_events.id',(w['id'],))],files=[dict(r) for r in c.execute('SELECT id,filename,mime,length(content) AS size,sha256,created_at FROM attachments WHERE workflow_id=?',(w['id'],))]))
        if method=='POST':
            d=h.body();action=d.get('action');comment=str(d.get('comment','')).strip()
            if len(comment)>2000:raise ValueError('Комментарий: не более 2000 символов')
            if d.get('version')!=w['version']:raise ValueError('Статус уже изменен. Обновите карточку')
            if user['role']=='viewer':raise PermissionError('Только чтение')
            if action=='submit':
                access(c,a,user,entity,id,True)
                if w['state'] not in ('draft','returned'):raise ValueError('Отправить можно только черновик или возвращенную запись')
                state='submitted'
            elif action in ('approve','return'):
                if user['role'] not in ('admin','editor'):raise PermissionError('Решение принимает ответственный')
                if action=='approve' and w['state']!='submitted':raise ValueError('Подтвердить можно только запись на проверке')
                if action=='return' and w['state'] not in ('submitted','approved'):raise ValueError('Запись уже доступна для редактирования')
                if action=='return' and not comment:raise ValueError('Укажите причину возврата')
                state='approved' if action=='approve' else 'returned'
            else:raise ValueError('Неизвестное действие')
            c.execute('UPDATE workflow SET state=?,comment=?,version=version+1 WHERE id=?',(state,comment,w['id']))
            c.execute('INSERT INTO review_events(workflow_id,actor_id,action,comment) VALUES(?,?,?,?)',(w['id'],user['id'],action,comment))
            a.audit(c,user['username'],action,entity,id,comment);c.commit();return send({'ok':True})
    match=re.fullmatch(r'/api/files/([a-z]+)/(\d+)',path)
    if match and method=='POST':
        entity,id=match[1],int(match[2]);row=access(c,a,user,entity,id,True);d=h.body()
        filename=Path(str(d.get('filename','')).replace('\\','/')).name
        if not filename or len(filename)>180:raise ValueError('Некорректное имя файла')
        try:blob=base64.b64decode(d.get('content',''),validate=True)
        except Exception:raise ValueError('Некорректное содержимое файла')
        if not 1<=len(blob)<=5_000_000:raise ValueError('Файл должен быть от 1 байта до 5 МБ')
        ext=Path(filename).suffix.lower();types={'.pdf':('application/pdf',b'%PDF-'),'.png':('image/png',b'\x89PNG\r\n\x1a\n'),'.jpg':('image/jpeg',b'\xff\xd8\xff'),'.jpeg':('image/jpeg',b'\xff\xd8\xff')}
        if ext not in types or not blob.startswith(types[ext][1]):raise ValueError('Разрешены PDF, PNG и JPEG с корректным заголовком')
        if c.execute('SELECT count(*) FROM attachments WHERE workflow_id=?',(row['review']['id'],)).fetchone()[0]>=10:raise ValueError('Не более 10 файлов на запись')
        id2=c.execute('INSERT INTO attachments(workflow_id,filename,mime,content,sha256,uploaded_by) VALUES(?,?,?,?,?,?)',(row['review']['id'],filename,types[ext][0],blob,hashlib.sha256(blob).hexdigest(),user['id'])).lastrowid
        after_save(c,user,entity,id);a.audit(c,user['username'],'attachment',entity,id,filename);c.commit();return send({'id':id2})
    match=re.fullmatch(r'/api/files/(\d+)',path)
    if match:
        file=c.execute('SELECT attachments.*,workflow.entity,workflow.record_id FROM attachments JOIN workflow ON workflow.id=workflow_id WHERE attachments.id=?',(int(match[1]),)).fetchone()
        if not file:raise LookupError('Файл не найден')
        access(c,a,user,file['entity'],file['record_id'],method=='DELETE')
        if method=='GET':h.send(200,file['content'],file['mime'],{'Content-Disposition':"attachment; filename*=UTF-8''"+quote(file['filename'])});return True
        if method=='DELETE':
            c.execute('DELETE FROM attachments WHERE id=?',(file['id'],));after_save(c,user,file['entity'],file['record_id']);a.audit(c,user['username'],'attachment_delete',file['entity'],file['record_id'],file['filename']);c.commit();return send({'ok':True})
    if path=='/api/snapshots':
        if user['role']=='teacher':raise PermissionError('Архив кафедры доступен ответственному и наблюдателю')
        if method=='GET':return send([dict(r) for r in c.execute('SELECT id,year,title,sha256,created_at FROM snapshots ORDER BY id DESC')])
        if method=='POST':
            if user['role'] not in ('admin','editor'):raise PermissionError('Утверждать отчет может ответственный')
            d=h.body();year=int(d['year']);title=str(d.get('title','')).strip()
            if not 1900<=year<=2100 or not 1<=len(title)<=200:raise ValueError('Укажите год и название до 200 символов')
            payload=json.dumps(a.report(c,year),ensure_ascii=False,sort_keys=True)
            id=c.execute('INSERT INTO snapshots(year,title,payload,sha256,created_by) VALUES(?,?,?,?,?)',(year,title,payload,hashlib.sha256(payload.encode()).hexdigest(),user['id'])).lastrowid
            a.audit(c,user['username'],'snapshot','reports',id,title);c.commit();return send({'id':id})
    match=re.fullmatch(r'/api/snapshots/(\d+)',path)
    if match and method=='GET':
        if user['role']=='teacher':raise PermissionError('Нет доступа к архиву кафедры')
        row=c.execute('SELECT * FROM snapshots WHERE id=?',(int(match[1]),)).fetchone()
        if not row:raise LookupError('Отчет не найден')
        return send({**dict(row),'report':json.loads(row['payload'])})
    if path.startswith('/api/import/'):
        if user['role'] not in ('admin','editor'):raise PermissionError('Импорт выполняет ответственный')
        entity=query.get('entity','publications')
        if entity not in SCIENTIFIC:raise ValueError('Выберите научный раздел')
        if path=='/api/import/template' and method=='GET':
            fields=a.CONFIG[entity]['fields'];keys=[f['key'] for f in fields]
            h.send(200,workbook(keys,[]),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',{'Content-Disposition':f'attachment; filename="{entity}-template.xlsx"'});return True
        if path in ('/api/import/preview','/api/import/example') and method=='POST':
            d=h.body()
            if path=='/api/import/example':
                if entity!='publications':raise ValueError('Учебный пример доступен для публикаций')
                name='Публикации_с_ошибками.xlsx' if d.get('invalid') else 'Публикации_пример.xlsx'
                blob=(a.ROOT/'docs'/'examples'/name).read_bytes()
            else:
                try:blob=base64.b64decode(d.get('content',''),validate=True)
                except Exception:raise ValueError('Некорректный файл')
            result=import_rows(c,a,user,entity,parse_xlsx(blob));token=secrets.token_urlsafe(24)
            c.execute('DELETE FROM import_batches WHERE expires<?',(time.time(),))
            c.execute('INSERT INTO import_batches VALUES(?,?,?,?,?,0)',(token,user['id'],entity,json.dumps(result,ensure_ascii=False),time.time()+1800));c.commit()
            return send({'token':token,'rows':result,'valid':not any(r['errors'] for r in result)})
        if path=='/api/import/commit' and method=='POST':
            d=h.body();batch=c.execute('SELECT * FROM import_batches WHERE token=? AND user_id=?',(d.get('token'),user['id'])).fetchone()
            if not batch or batch['expires']<time.time() or batch['committed']:raise ValueError('Предпросмотр истек или уже импортирован')
            result=json.loads(batch['payload']);entity=batch['entity']
            if any(r['errors'] for r in result):raise ValueError('Сначала исправьте ошибки файла')
            if any(r['warnings'] for r in result) and d.get('accept_duplicates') is not True:raise ValueError('Подтвердите возможные дубликаты')
            # Claim once inside a write transaction: concurrent submissions cannot duplicate rows.
            if not c.execute('UPDATE import_batches SET committed=1 WHERE token=? AND committed=0',(batch['token'],)).rowcount:raise ValueError('Файл уже импортирован')
            ids=[]
            for r in result:
                id=a.save(c,entity,r['data'],user['username']);after_save(c,user,entity,id);ids.append(id)
            a.audit(c,user['username'],'import',entity,None,str(len(ids)));c.commit();return send({'ids':ids})
    return False
