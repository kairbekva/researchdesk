"""Integration tests use a temporary SQLite DB, never the delivered demo DB."""
import sys, tempfile, unittest, threading, json, http.client, sqlite3
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app

class ResearchDeskTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();app.DB=Path(cls.tmp.name)/'test.db';app.init_db(True)
        cls.server=app.make_server(0);cls.port=cls.server.server_port
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
    @classmethod
    def tearDownClass(cls):cls.server.shutdown();cls.server.server_close();cls.tmp.cleanup()
    def setUp(self):self.cookie='';self.csrf='';self.login('admin')
    def req(self,path,method='GET',data=None,headers=None):
        conn=http.client.HTTPConnection('127.0.0.1',self.port)
        h={'Content-Type':'application/json','Cookie':self.cookie,'X-CSRF-Token':self.csrf};h.update(headers or {})
        conn.request(method,path,json.dumps(data) if data is not None else None,h);r=conn.getresponse();body=r.read();status=r.status
        if r.getheader('Set-Cookie'):self.cookie=r.getheader('Set-Cookie').split(';')[0]
        ctype=r.getheader('Content-Type','');conn.close()
        return status,json.loads(body) if ctype.startswith('application/json') else body
    def login(self,name):
        self.assertEqual(self.req('/api/login','POST',dict(username=name,password='Demo2026!'))[0],200)
        self.csrf=self.req('/api/me')[1]['csrf']
    def pub(self,**kw):
        d=dict(title='Тестовая статья',kind='Статья',year=2026,venue='Тест',doi='',indexing='Без индексации',status='Опубликована',authors=[1,2],notes='');d.update(kw);return d
    def test_01_integrity(self):
        with app.connect() as c:self.assertEqual(c.execute('PRAGMA integrity_check').fetchone()[0],'ok');self.assertEqual(c.execute('PRAGMA foreign_key_check').fetchall(),[])
    def test_02_report_deduplication(self):
        r=self.req('/api/report?year=2026')[1];self.assertEqual(r['publications'],9);self.assertEqual(sum(x['publications'] for x in r['employees']),18);self.assertEqual(r['funding'],{'KZT':'3900000.00'})
    def test_03_crud(self):
        code,r=self.req('/api/publications','POST',self.pub());self.assertEqual(code,200);id=r['id']
        self.assertEqual(self.req('/api/publications/'+str(id),'PUT',self.pub(title='Исправлено',authors=[3]))[0],200)
        row=self.req('/api/publications/'+str(id))[1][0];self.assertEqual(row['title'],'Исправлено');self.assertEqual(row['authors'],[3])
        self.assertEqual(self.req('/api/publications/'+str(id),'DELETE')[0],200)
    def test_04_viewer_cannot_write(self):
        self.login('viewer');self.assertEqual(self.req('/api/publications','POST',self.pub())[0],403)
        self.assertEqual(self.req('/api/users')[0],403);self.assertEqual(self.req('/api/backup')[0],403)
    def test_05_editor_cannot_manage_users(self):
        self.login('research');self.assertEqual(self.req('/api/users')[0],403);self.assertEqual(self.req('/api/audit')[0],403)
    def test_06_csrf(self):self.assertEqual(self.req('/api/publications','POST',self.pub(),{'X-CSRF-Token':'wrong'})[0],403)
    def test_07_duplicate_doi(self):
        code,r=self.req('/api/publications','POST',self.pub(doi='10.1234/TEST'));self.assertEqual(code,200)
        self.assertEqual(self.req('/api/publications','POST',self.pub(doi='https://doi.org/10.1234/test'))[0],409)
        self.req('/api/publications/'+str(r['id']),'DELETE')
    def test_08_foreign_key_restrict(self):self.assertEqual(self.req('/api/employees/1','DELETE')[0],409)
    def test_09_invalid_relation_rolls_back(self):
        before=len(self.req('/api/publications')[1]);self.assertEqual(self.req('/api/publications','POST',self.pub(authors=[99999]))[0],409)
        self.assertEqual(len(self.req('/api/publications')[1]),before)
    def test_10_invalid_year(self):self.assertEqual(self.req('/api/publications','POST',self.pub(year=2200))[0],400)
    def test_11_reversed_dates(self):
        row=self.req('/api/projects/1')[1][0];row['end_date']='2020-01-01';self.assertEqual(self.req('/api/projects/1','PUT',row)[0],400)
    def test_12_exact_money(self):
        row=self.req('/api/grants/1')[1][0];original=row['amount'];row['amount']='0.29'
        self.assertEqual(self.req('/api/grants/1','PUT',row)[0],200);self.assertEqual(self.req('/api/grants/1')[1][0]['amount_minor'],29)
        row['amount']=original;self.req('/api/grants/1','PUT',row)
    def test_13_filters(self):
        r=self.req('/api/publications?year=2025&employee=4')[1];self.assertTrue(r);self.assertTrue(all(x['year']==2025 and 4 in x['authors'] for x in r))
    def test_14_csv_formula_escape(self):
        code,r=self.req('/api/publications','POST',self.pub(title='=HYPERLINK("bad")'));self.assertEqual(code,200)
        csv=self.req('/api/publications.csv')[1].decode('utf-8-sig');self.assertIn("'=HYPERLINK",csv)
        self.req('/api/publications/'+str(r['id']),'DELETE')
    def test_15_backup(self):
        code,data=self.req('/api/backup');self.assertEqual(code,200);p=Path(self.tmp.name)/'backup.db';p.write_bytes(data)
        with sqlite3.connect(p,factory=app.Connection) as c:self.assertEqual(c.execute('PRAGMA integrity_check').fetchone()[0],'ok');self.assertEqual(c.execute('SELECT COUNT(*) FROM sessions').fetchone()[0],0)
    def test_16_last_admin(self):
        row=self.req('/api/users/1')[1][0];row['role']='viewer';self.assertEqual(self.req('/api/users/1','PUT',row)[0],400)
    def test_17_anonymous(self):
        self.cookie='';self.assertEqual(self.req('/api/publications')[0],401)
    def test_18_host_origin(self):
        self.assertEqual(self.req('/api/me',headers={'Host':'evil.example'})[0],403)
        self.assertEqual(self.req('/api/publications','POST',self.pub(),{'Origin':'http://evil.example'})[0],403)
    def test_19_search_cyrillic(self):
        from urllib.parse import quote
        self.assertTrue(self.req('/api/employees?q='+quote('ИВАНОВА'))[1])
    def test_20_no_password_exposure(self):
        self.assertNotIn('password_hash',json.dumps(self.req('/api/users')[1]));self.assertNotIn('password_hash',json.dumps(self.req('/api/audit')[1]))
    def test_21_empty_authors(self):self.assertEqual(self.req('/api/publications','POST',self.pub(authors=[]))[0],400)
    def test_22_money_reject_negative(self):
        r=self.req('/api/grants/1')[1][0];r['amount']='-1';self.assertEqual(self.req('/api/grants/1','PUT',r)[0],400)
    def test_23_all_modules_read(self):
        for entity in app.CONFIG:self.assertEqual(self.req('/api/'+entity)[0],200)
    def test_24_project_intersection(self):
        self.assertEqual(self.req('/api/report?year=2024')[1]['projects'],0);self.assertEqual(self.req('/api/report?year=2027')[1]['projects'],2)
    def test_25_logout(self):
        self.assertEqual(self.req('/api/logout','POST',{})[0],200);self.assertEqual(self.req('/api/me')[0],401)
if __name__=='__main__':unittest.main(verbosity=2)
