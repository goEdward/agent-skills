import io
import json
import unittest
from pathlib import Path
from openpyxl import Workbook
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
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

    def test_streaming_reader_sees_every_sku_and_keeps_existing_extent(self):
        from copy import deepcopy
        from openpyxl import load_workbook
        second = deepcopy(self.row)
        second['values']['sku'] = '000013'
        self.p['rows'].append(second)
        for extra in (False, True):
            data = self.data
            if extra:
                book = load_workbook(io.BytesIO(data))
                book.active['Z30'] = 'preserve'
                buf = io.BytesIO()
                book.save(buf)
                book.close()
                data = buf.getvalue()
            self.p['sha256'] = l.digest(data)
            out = l.build(data, 'Template', l.plan(data, self.p))
            for streaming in (True, False):
                book = load_workbook(io.BytesIO(out), read_only=streaming)
                try:
                    values = list(book.active.values)
                    self.assertEqual([v[0] for v in values[3:5]], ['000012', '000013'])
                    if extra:
                        self.assertEqual(values[-1][-1], 'preserve')
                finally:
                    book.close()

    def test_installer_detects_missing_excel_support(self):
        import runpy
        from unittest.mock import patch
        root = Path(__file__).resolve().parents[3]
        if not (root / 'setup.py').is_file():
            self.skipTest('installer test requires a repository checkout')
        setup = runpy.run_path(str(root / 'setup.py'))
        with patch('subprocess.run') as probe:
            probe.return_value.returncode = 1
            self.assertEqual(setup['missing_dependencies']({'amazon-listing-upload'}), ['openpyxl'])
            probe.return_value.returncode = 0
            self.assertEqual(setup['missing_dependencies']({'amazon-listing-upload'}), [])

    def test_notion_card_binding(self):
        link = dict(page_id='1'*32, variant='blue', snapshot='a'*64, fields={'title':'title'})
        self.row['notion'] = link
        card = dict(site='US', page_id=link['page_id'], variant='blue', snapshot=link['snapshot'],
                    fields={'title':self.row['values']['title']}, st_status='unverified')
        cards = {'000012':card}
        self.assertIn('000012', l.check_cards(self.p, cards, True))
        for change in (dict(variant='red'),dict(page_id='2'*32),dict(site='DE'),
                       dict(snapshot='b'*64),dict(fields={'title':'other'})):
            with self.assertRaises(ValueError):
                l.check_cards(self.p, {'000012':{**card,**change}}, True)
        with self.assertRaises(ValueError):
            l.check_cards(self.p, None, True)
        link['fields']['terms'] = 'st'
        card['fields']['st'] = self.row['values']['terms'] = 'shelf'
        self.assertEqual(l.check_cards(self.p,cards,False)['000012']['st_status'], 'unverified')
        with self.assertRaises(ValueError):
            l.check_cards(self.p,cards,True)
        link['st_ack'] = 'unverified'
        l.check_cards(self.p,cards,True)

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
