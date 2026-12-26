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

    def test_field_identity_is_independent_of_plan(self):
        from copy import deepcopy
        for key in ('sku', 'action'):
            plan = deepcopy(self.p)
            cols = plan['columns']
            cols[key], cols['title'] = cols['title'], cols[key]
            with self.assertRaisesRegex(ValueError, '关键机器字段'):
                l.plan(self.data, plan)
        l.check_machine_field('sku', 'contribution_sku#1.value', 'US')
        l.check_machine_field('action', '::record_action', 'US')
        l.check_machine_field('sku', '::sku', 'DE')
        l.check_machine_field('action', 'update_delete', 'DE')
        l.check_machine_field('parent_sku', 'child_parent_sku_relationship#1.parent_sku', 'DE')
        name = 'item_name[marketplace_id=ATVPDKIKX0DER]#1.value'
        l.check_machine_field('title', name, 'US')
        with self.assertRaisesRegex(ValueError, '站点'):
            l.check_machine_field('title', name, 'DE')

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
        card = dict(seller_sku='000012', site='US', page_id=link['page_id'], variant='blue', snapshot=link['snapshot'],
                    fields={'title':self.row['values']['title']}, st_status='unverified')
        cards = {'000012':card}
        self.assertIn('000012', l.check_cards(self.p, cards, True))
        for change in (dict(variant='red'),dict(page_id='2'*32),dict(site='DE'),
                       dict(snapshot='b'*64),dict(fields={'title':'other'})):
            with self.assertRaises(ValueError):
                l.check_cards(self.p, {'000012':{**card,**change}}, True)
        with self.assertRaises(ValueError):
            l.check_cards(self.p, None, True)
        self.p['columns']['terms'] = dict(id='generic_keyword',col='E')
        link['fields']['terms'] = 'st'
        card['fields']['st'] = self.row['values']['terms'] = 'shelf'
        self.assertEqual(l.check_cards(self.p,cards,False)['000012']['st_status'], 'unverified')
        with self.assertRaises(ValueError):
            l.check_cards(self.p,cards,True)
        link['st_ack'] = 'unverified'
        for change in (dict(st_status='unused'),dict(seller_sku='other')):
            with self.assertRaises(ValueError):
                l.check_cards(self.p, {'000012':{**card,**change}}, True)
        link['fields']['title']='st'
        with self.assertRaises(ValueError):
            l.check_cards(self.p,cards,True)
        link['fields']['title']='title'
        l.check_cards(self.p,cards,True)

    def test_plan_boundaries(self):
        from copy import deepcopy
        for key, value in [('weight','-1'),('title','a\x01b'),('action','Delete')]:
            p=deepcopy(self.p)
            p['rows'][0]['values'][key]=value
            if key=='action':
                p['columns']['action']['allowed'].append(value)
                p['actions']['new']=value
            with self.assertRaises(ValueError):
                l.plan(self.data,p)
        self.p['columns']['weight']['kind']='Number'
        with self.assertRaises(ValueError):
            l.plan(self.data,self.p)

    def test_sheet_rules(self):
        from openpyxl.worksheet.datavalidation import DataValidation
        from openpyxl import load_workbook
        book = load_workbook(io.BytesIO(self.data))
        ws=book.active
        ws.column_dimensions['D'].hidden=True
        rule=DataValidation(type="decimal",operator="between",formula1=1,formula2=5)
        rule.add("D4")
        ws.add_data_validation(rule)
        def prepare():
            buf=io.BytesIO()
            book.save(buf)
            data=buf.getvalue()
            self.p['sha256']=l.digest(data)
            return data
        data=prepare()
        warnings=set()
        l.plan(data,self.p,warnings)
        self.assertTrue(any("隐藏列" in w for w in warnings))
        self.row['values']['weight']='6'
        with self.assertRaises(ValueError):
            l.plan(data,self.p)
        self.row['values']['weight']='2'
        ws.sheet_state='hidden'
        with self.assertRaises(ValueError):
            l.plan(prepare(),self.p)

    def test_private_paths(self):
        from tempfile import TemporaryDirectory
        import os
        with TemporaryDirectory() as folder:
            target=Path(folder)/'new'/'out.xlsx'
            l.save(target,self.data)
            if os.name != 'nt':
                self.assertEqual(target.stat().st_mode & 0o077,0)
                link=target.parent/'link'
                link.symlink_to(target.parent/'other')
                with self.assertRaises(ValueError):
                    l.save(link,self.data)
                self.assertFalse(link.exists())
            with self.assertRaises(ValueError):
                l.inspect(target,['US','EXAMPLE'])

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
                preview=l.run(a)
                self.assertTrue(preview['warnings'])
                self.assertIsNone(preview['review'])
                self.p['acknowledged_warnings']=preview['warnings']
                req.write_text(l.dump(self.p),encoding='utf8')
                code=l.run(a)['review']
                self.p.pop('acknowledged_warnings')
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

    def test_crlf_and_cr_roundtrip_pass_build_and_differences(self):
        self.row['values']['title'] = 'Line 1\r\nLine 2\rLine 3'
        edits = l.plan(self.data, self.p)
        result = l.build(self.data, 'Template', edits)
        self.assertEqual(l.differences(result, 'Template', edits), {})

    def test_patch_handles_missing_r_attributes_on_rows_and_cells(self):
        from xml.dom import minidom
        from zipfile import ZipFile
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f'<worksheet xmlns="{l.NS}">'
            '<dimension ref="A1:C3"/>'
            '<sheetData>'
            '<row><c><v>1</v></c><c><v>2</v></c></row>'
            '<row><c t="inlineStr"><is><t>sku</t></is></c><c/><c t="inlineStr"><is><t>title</t></is></c></row>'
            '<row><c/><c/><c/></row>'
            '</sheetData>'
            '</worksheet>'
        ).encode('utf-8')
        patched = l.patch(xml, {'B2': ('hello', 'text'), 'A3': ('sku-1', 'text'), 'D4': ('42', 'number')})
        doc = minidom.parseString(patched)
        cells = {c.getAttribute('r'): c for c in doc.getElementsByTagNameNS(l.NS, 'c')}
        self.assertIn('B2', cells)
        self.assertIn('A3', cells)
        self.assertIn('D4', cells)
        self.assertEqual(cells['B2'].getElementsByTagNameNS(l.NS, 't')[0].firstChild.nodeValue, 'hello')
        self.assertEqual(cells['D4'].getElementsByTagNameNS(l.NS, 'v')[0].firstChild.nodeValue, '42')
        # Also verify roundtrip through openpyxl when built into a workbook
        buf = io.BytesIO()
        with ZipFile(io.BytesIO(self.data)) as src, ZipFile(buf, 'w') as dst:
            sheet_name = l.target(src, 'Template')
            for item in src.infolist():
                raw = src.read(item)
                if item.filename == sheet_name:
                    doc2 = minidom.parseString(raw)
                    for row in doc2.getElementsByTagNameNS(l.NS, 'row'):
                        if row.getAttribute('r') in ('1', '2'):
                            row.removeAttribute('r')
                    raw = doc2.toxml(encoding='utf-8')
                dst.writestr(item, raw)
        stripped = buf.getvalue()
        self.p['sha256'] = l.digest(stripped)
        built = l.build(stripped, 'Template', l.plan(stripped, self.p))
        self.assertEqual(l.differences(built, 'Template', l.plan(stripped, self.p)), {})

    def test_build_clears_source_zip_flag_bits_on_rewritten_entries(self):
        from zipfile import ZipFile, ZipInfo
        buf = io.BytesIO()
        with ZipFile(io.BytesIO(self.data)) as src, ZipFile(buf, 'w') as dst:
            for item in src.infolist():
                info = ZipInfo(filename=item.filename, date_time=item.date_time)
                info.compress_type = item.compress_type
                info.flag_bits = 0x08
                dst.writestr(info, src.read(item))
        flagged = buf.getvalue()
        self.p['sha256'] = l.digest(flagged)
        out = l.build(flagged, 'Template', l.plan(flagged, self.p))
        with ZipFile(io.BytesIO(out)) as z:
            for info in z.infolist():
                self.assertEqual(info.flag_bits & 0x08, 0, info.filename)

    def test_partial_write_only_removes_new_audit(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        with TemporaryDirectory() as temp:
            path = Path(temp) / 'draft.audit.json'
            with patch.object(l.os, 'fsync', side_effect=OSError('disk full')):
                with self.assertRaises(OSError):
                    l.save(path, b'{}')
            self.assertFalse(path.exists())
            path.write_bytes(b'prior')
            with self.assertRaises(FileExistsError):
                l.save(path, b'{}')
            self.assertEqual(path.read_bytes(), b'prior')

    def test_write_prevents_orphan_audit_on_failure_and_blocks_existing_audit(self):
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from unittest.mock import patch as mock_patch
        with TemporaryDirectory() as temp:
            src, req, out = [Path(temp) / name for name in ('in.xlsx', 'plan.json', 'out.xlsx')]
            audit = out.with_suffix('.audit.json')
            src.write_bytes(self.data)
            req.write_text(l.dump(self.p), encoding='utf-8')
            a = SimpleNamespace(command='review', args=[src, req], full_ack=False)
            self.p['acknowledged_warnings'] = l.run(a)['warnings']
            req.write_text(l.dump(self.p), encoding='utf-8')
            token = l.run(a)['review']
            # Pre-existing audit blocks write without writing xlsx
            audit.write_text('{}', encoding='utf-8')
            a = SimpleNamespace(command='write', args=[src, req, out], mode='new', approve=token, full_ack=False)
            with self.assertRaises(ValueError):
                l.run(a)
            self.assertFalse(out.exists())
            audit.unlink()
            # Failed build leaves no orphan audit
            with mock_patch.object(l, 'build', side_effect=ValueError('boom')):
                with self.assertRaises(ValueError):
                    l.run(a)
            self.assertFalse(out.exists())
            self.assertFalse(audit.exists())
            # Failed audit save cleans up out
            orig_save = l.save
            def fail_on_audit(path, data):
                if str(path).endswith('.audit.json'):
                    raise OSError('disk full')
                return orig_save(path, data)
            with mock_patch.object(l, 'save', side_effect=fail_on_audit):
                with self.assertRaises(OSError):
                    l.run(a)
            self.assertFalse(out.exists())
            self.assertFalse(audit.exists())

            def interrupt_after_save(path, data):
                identity = orig_save(path, data)
                if path == out:
                    raise KeyboardInterrupt
                return identity
            with mock_patch.object(l, 'save', side_effect=interrupt_after_save):
                with self.assertRaises(KeyboardInterrupt):
                    l.run(a)
            self.assertEqual(json.loads(audit.read_bytes())['output_sha256'], l.digest(out.read_bytes()))

    def test_inspect_bad_arg_count_raises_clean_value_error(self):
        from types import SimpleNamespace
        for bad_args in ([], ['template.xlsx', 'US'], ['template.xlsx', 'US', 'LAMP', 'EXTRA']):
            with self.assertRaises(ValueError):
                l.run(SimpleNamespace(command='inspect', args=bad_args, profile={}))


if __name__=='__main__':
    unittest.main()
