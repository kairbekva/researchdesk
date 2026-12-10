import base64, hashlib, json, sqlite3, tempfile, threading, unittest
from pathlib import Path
import test_app
import app, features

class VersionTwoTests(unittest.TestCase):
    req=test_app.ResearchDeskTests.req
    login=test_app.ResearchDeskTests.login
    pub=test_app.ResearchDeskTests.pub
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();app.DB=Path(self.tmp.name)/'test.db';app.init_db(True)
        self.server=app.make_server(0);self.port=self.server.server_port
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.cookie='';self.csrf='';self.login('teacher')
    def tearDown(self):self.server.shutdown();self.server.server_close();self.thread.join();self.tmp.cleanup()
    def new(self,**kw):
        code,r=self.req('/api/publications','POST',self.pub(**kw));self.assertEqual(code,200,r);return r['id']
    def action(self,id,action,comment=''):
        code,r=self.req(f'/api/workflow/publications/{id}');self.assertEqual(code,200,r)
        return self.req(f'/api/workflow/publications/{id}','POST',dict(action=action,comment=comment,version=r['review']['version']))
    def approve(self,id):
        self.assertEqual(self.action(id,'submit')[0],200);self.login('research');self.assertEqual(self.action(id,'approve')[0],200)
    def excel(self,items):
        keys=[f['key'] for f in app.CONFIG['publications']['fields']]
        content=features.workbook(keys,[[','.join(map(str,r[k])) if isinstance(r[k],list) else r[k] for k in keys] for r in items])
        return {'content':base64.b64encode(content).decode()}
    def test_26_teacher_scope(self):
        rows=self.req('/api/publications')[1];self.assertTrue(rows);self.assertTrue(all(1 in r['authors'] for r in rows))
        self.assertEqual(self.req('/api/users')[0],403)
        self.assertEqual(self.req('/api/snapshots')[0],403)
        self.assertEqual(self.req('/api/employees','POST',{})[0],403)
        foreign=next(r for r in self.req('/api/publications')[1] if r['id']==1)
        self.assertEqual(self.req('/api/publications/1','PUT',foreign)[0],403)
    def test_27_cannot_impersonate_author(self):
        self.assertEqual(self.req('/api/publications','POST',self.pub(authors=[2,3]))[0],403)
        id=self.new();self.assertEqual(self.req(f'/api/publications/{id}','PUT',self.pub(authors=[2,3]))[0],403)
    def test_28_workflow_report(self):
        id=self.new();self.login('admin');self.assertEqual(self.req('/api/report?year=2026')[1]['publications'],9)
        self.login('teacher');self.approve(id);self.assertEqual(self.req('/api/report?year=2026')[1]['publications'],10)
        self.login('teacher');self.assertEqual(self.req(f'/api/publications/{id}','PUT',self.pub())[0],403)
    def test_29_return_and_resubmit(self):
        id=self.new();self.action(id,'submit');self.login('research')
        self.assertEqual(self.action(id,'return')[0],400)
        self.assertEqual(self.action(id,'return','Добавьте источник')[0],200)
        self.login('teacher');self.assertEqual(self.req(f'/api/publications/{id}','PUT',self.pub(title='Уточнено'))[0],200)
        self.assertEqual(self.action(id,'submit')[0],200)
    def test_30_no_teacher_approval_or_double_submit(self):
        id=self.new();self.assertEqual(self.action(id,'approve')[0],403);self.action(id,'submit');self.assertIn(self.action(id,'submit')[0],(400,403))
    def test_31_stale_version(self):
        id=self.new();data=self.pub(_version=1)
        self.assertEqual(self.req(f'/api/publications/{id}','PUT',data)[0],200)
        self.assertEqual(self.req(f'/api/publications/{id}','PUT',data)[0],400)
    def test_32_attachments_and_backup(self):
        id=self.new();blob=b'%PDF-1.4\nDemo test only'
        code,r=self.req(f'/api/files/publications/{id}','POST',dict(filename='article.pdf',content=base64.b64encode(blob).decode()));self.assertEqual(code,200,r)
        self.assertEqual(self.req('/api/files/'+str(r['id']))[1],blob)
        self.login('admin');p=Path(self.tmp.name)/'copy.db';p.write_bytes(self.req('/api/backup')[1])
        with sqlite3.connect(p,factory=app.Connection) as c:self.assertEqual(c.execute('SELECT content FROM attachments').fetchone()[0],blob)
    def test_33_invalid_attachment(self):
        id=self.new()
        for filename,blob in [('a.exe',b'MZ'),('fake.pdf',b'<script>')]:self.assertEqual(self.req(f'/api/files/publications/{id}','POST',dict(filename=filename,content=base64.b64encode(blob).decode()))[0],400)
    def test_34_file_scope_and_delete(self):
        self.login('admin');id=self.new(authors=[2]);fid=self.req(f'/api/files/publications/{id}','POST',dict(filename='x.pdf',content=base64.b64encode(b'%PDF-test').decode()))[1]['id']
        self.login('teacher');self.assertEqual(self.req('/api/files/'+str(fid))[0],403);self.assertEqual(self.req('/api/files/'+str(fid),'DELETE')[0],403)
        self.login('admin');self.assertEqual(self.req('/api/files/'+str(fid),'DELETE')[0],200)
    def test_35_immutable_report(self):
        self.login('admin');id=self.req('/api/snapshots','POST',dict(year=2026,title='Первый отчет'))[1]['id'];old=self.req('/api/snapshots/'+str(id))[1]
        self.new();self.assertEqual(self.req('/api/snapshots/'+str(id))[1]['payload'],old['payload'])
        self.assertEqual(hashlib.sha256(old['payload'].encode()).hexdigest(),old['sha256'])
        with app.connect() as c:
            with self.assertRaises(sqlite3.IntegrityError):c.execute('DELETE FROM snapshots WHERE id=?',(id,))
            with self.assertRaises(sqlite3.IntegrityError):c.execute('UPDATE snapshots SET title=? WHERE id=?',('x',id))
    def test_36_trends_and_personal_report(self):
        r=self.req('/api/trends?from=2025&to=2026&employee=2')[1];self.assertEqual(len(r),2)
        self.assertEqual(len(r[1]['employees']),1);self.assertIn('Иванова',r[1]['employees'][0]['name'])
        self.assertEqual(self.req('/api/trends?from=1900&to=2100')[0],400)
    def test_37_preview_commit_replay(self):
        self.login('research');before=len(self.req('/api/publications')[1]);code,r=self.req('/api/import/preview?entity=publications','POST',self.excel([self.pub(title='Новая XLSX статья')]))
        self.assertEqual(code,200,r);self.assertTrue(r['valid']);self.assertEqual(len(self.req('/api/publications')[1]),before)
        code,result=self.req('/api/import/commit','POST',dict(token=r['token']));self.assertEqual(code,200,result)
        row=self.req('/api/publications/'+str(result['ids'][0]))[1][0];self.assertEqual(row['review']['state'],'draft')
        self.assertEqual(self.req('/api/import/commit','POST',dict(token=r['token']))[0],400)
    def test_38_import_error_no_changes(self):
        self.login('research');before=len(self.req('/api/publications')[1]);r=self.req('/api/import/preview','POST',self.excel([self.pub(authors=[999]),self.pub(year=2200)]))[1]
        self.assertFalse(r['valid']);self.assertTrue(all(x['errors'] for x in r['rows']));self.assertEqual(len(self.req('/api/publications')[1]),before)
        self.assertEqual(self.req('/api/import/commit','POST',dict(token=r['token']))[0],400)
    def test_39_import_duplicate_ack_and_transaction(self):
        self.login('research');r=self.req('/api/import/preview','POST',self.excel([self.pub(doi='10.1234/collision'),self.pub(doi='10.1234/collision')]))[1]
        before=len(self.req('/api/publications')[1]);self.assertEqual(self.req('/api/import/commit','POST',dict(token=r['token']))[0],400)
        self.assertFalse(r['valid']);self.assertEqual(self.req('/api/import/commit','POST',dict(token=r['token'],accept_duplicates=True))[0],400)
        self.assertEqual(len(self.req('/api/publications')[1]),before)
    def test_40_import_permissions(self):
        self.assertEqual(self.req('/api/import/preview','POST',{})[0],403)
        self.login('viewer');self.assertEqual(self.req('/api/snapshots','POST',{})[0],403)
    def test_41_reapproval_after_manager_edit(self):
        self.login('admin');r=self.req('/api/publications/1')[1][0]
        self.assertEqual(self.req('/api/publications/1','PUT',r)[0],200)
        self.assertEqual(self.req('/api/publications/1')[1][0]['review']['state'],'draft')
        self.assertEqual(self.req('/api/report?year=2026')[1]['publications'],8)
    def test_42_migration_idempotence(self):
        id=self.new();app.init_db(True)
        self.assertEqual(self.req('/api/publications/'+str(id))[1][0]['review']['state'],'draft')
        with app.connect() as c:self.assertEqual(c.execute('PRAGMA user_version').fetchone()[0],2);self.assertEqual(c.execute('PRAGMA foreign_key_check').fetchall(),[])
    def test_43_late_conflict_rolls_back_import(self):
        self.login('research');r=self.req('/api/import/preview','POST',self.excel([self.pub(title='Первый'),self.pub(title='Второй',doi='10.1234/late')]))[1]
        self.assertTrue(r['valid']);self.new(title='Внешняя запись',doi='10.1234/late');before=len(self.req('/api/publications')[1])
        self.assertEqual(self.req('/api/import/commit','POST',dict(token=r['token']))[0],409)
        self.assertEqual(len(self.req('/api/publications')[1]),before)
    def test_44_review_listing_scope(self):
        rows=self.req('/api/reviews')[1];self.assertIsInstance(rows,list);self.assertTrue(rows)
        for r in rows:self.assertEqual(self.req(f"/api/workflow/{r['entity']}/{r['record_id']}")[0],200)
    def test_45_bundled_excel_examples(self):
        self.login('research')
        self.assertTrue(self.req('/api/import/example','POST',{'invalid':False})[1]['valid'])
        self.assertFalse(self.req('/api/import/example','POST',{'invalid':True})[1]['valid'])
        for entity in features.SCIENTIFIC:
            code,blob=self.req('/api/import/template?entity='+entity);self.assertEqual(code,200)
            self.assertEqual(features.parse_xlsx(blob)[0],[f['key'] for f in app.CONFIG[entity]['fields']])

if __name__=='__main__':unittest.main(verbosity=2)
