import io
import json
import unittest
from pathlib import Path
from openpyxl import Workbook
import listing as l


class Test(unittest.TestCase):
    def setUp(self):
        self.p = p = json.loads((Path(__file__).resolve().parents[1]/'templates/plan.json').read_bytes())
        self.row = p['rows'][0]
        self.row['values'].update(sku='000012',title='=Ä & <weiß>  ')
        wb = Workbook()
        ws = wb.active
        ws.title = p['sheet']
        for spec in p['columns'].values():
            ws[spec['col']+'3'] = spec['id']
        ws['A4'].number_format = '@'
        wb.create_sheet('Rules')['B2'] = '=1+1'
        buf = io.BytesIO()
        wb.save(buf)
        self.data = buf.getvalue()
        p['sha256'] = l.digest(self.data)

    def test_copy(self):
        edits = l.plan(self.data,self.p)
        result = l.build(self.data,'Template',edits)
        edits['A4'] = ('changed','text')
        self.assertEqual(list(l.differences(result,'Template',edits)),['A4'])

    def test_fail(self):
        for key,value in [('sha256','wrong'),('requested',[]),('rows',[self.row]*2),('mode','delete')]:
            with self.assertRaises(ValueError):
                l.plan(self.data,dict(self.p,**{key:value}))
        self.row['required'].append('missing')
        with self.assertRaises(ValueError):
            l.plan(self.data,self.p)

    def test_workflow(self):
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        with TemporaryDirectory() as temp:
            src,req,out = [Path(temp)/name for name in ('in.xlsx','plan.json','out.xlsx')]
            src.write_bytes(self.data)
            a = SimpleNamespace(command='review', args=[src,req],full_ack=False)
            for mode in ['new','partial','full']:
                self.p.update(mode=mode,actions={mode:mode},baseline_review='compared')
                self.row['values']['action']=mode
                self.p['columns']['action']['allowed']=[mode]
                req.write_text(l.dump(self.p),encoding='utf8')
                a.command='review'
                a.args=[src,req]
                code=l.run(a)['review']
                a.command='write'
                a.mode=mode
                a.approve='invalid'
                a.args.append(out)
                with self.assertRaises(ValueError):
                    l.run(a)
                a.approve=code
                if mode=='full':
                    with self.assertRaises(ValueError):
                        l.run(a)
                    a.full_ack=True
                self.assertEqual(l.run(a)['verified'],4)
                a.command='diagnose'
                self.assertEqual(l.run(a)['differences'],{})
                out.unlink()
                out.with_suffix('.audit.json').unlink()

    def test_variations(self):
        from copy import deepcopy
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(self.data))
        ws = wb.active
        for col,key in zip('EFG',['relationship','theme','parent_sku']):
            self.p['columns'][key]=dict(col=col,id=key)
            ws[col+'3']=key
        buf=io.BytesIO()
        wb.save(buf)
        data=buf.getvalue()
        self.p['sha256']=l.digest(data)
        self.row['role']='parent'
        self.row['values'].update(relationship='parent',theme='Color')
        self.row['sources'].update(relationship='test',theme='test',parent_sku='test')
        child=deepcopy(self.row)
        child['role']='child'
        child['values'].update(relationship='child',sku='Black',parent_sku='000012')
        self.p['rows'].append(child)
        l.build(data,'Template',l.plan(data,self.p))
        child['values']['theme']='Size'
        with self.assertRaises(ValueError):
            l.plan(data,self.p)

    def test_units(self):
        self.assertEqual(l.convert('25.4','cm','in'),'10.00')
        self.assertEqual(l.convert('500','g','lb'),'1.10')
        with self.assertRaises(ValueError):
            l.convert('1','g','in')


if __name__=='__main__':
    unittest.main()
