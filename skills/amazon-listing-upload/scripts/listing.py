"""Offline template reader, reviewed plan writer and discrepancy finder."""
import argparse
import hashlib
import io
import json
import os
import posixpath
import csv
import re
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from xml.dom import minidom
from zipfile import ZipFile, ZipInfo
from openpyxl import load_workbook
from openpyxl.utils.cell import range_boundaries
from openpyxl.utils import column_index_from_string as index, get_column_letter as letter

HOME = Path.home() / '.amazon-listing-upload'
REPO = Path(__file__).resolve().parents[3]
NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
UNITS = [dict(mm='1', cm='10', m='1000', **{'in':'25.4', 'ft':'304.8'}),
         dict(g='1', kg='1000', lb='453.59237', oz='28.349523125')]


def _configure_utf8_streams():
    for stream, errors in ((sys.stdin, 'strict'), (sys.stdout, 'replace'), (sys.stderr, 'replace')):
        reconfigure = getattr(stream, 'reconfigure', None)
        if callable(reconfigure):
            try:
                reconfigure(encoding='utf-8', errors=errors)
            except (AttributeError, ValueError, OSError):
                pass


def normalize_newlines(value):
    return value.replace('\r\n', '\n').replace('\r', '\n')


def fresh_zip_info(item):
    info = ZipInfo(filename=item.filename, date_time=item.date_time)
    info.compress_type = item.compress_type
    info.external_attr = item.external_attr
    return info


def check(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2, default=str)


def rollback(path, identity):
    try:
        if os.path.samestat(path.lstat(), identity):
            path.unlink()
    except FileNotFoundError:
        pass


def save(path, data):
    check(not path.is_symlink(), '目标不能是链接')
    parent = path.parent.resolve()
    check(not parent.is_relative_to(REPO), '请将数据保存在仓库外')
    for folder in reversed([parent, *parent.parents]):
        if not folder.exists():
            folder.mkdir(mode=0o700, exist_ok=True)
    dest = parent / path.name
    fd = os.open(dest, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600)
    identity = os.fstat(fd)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        check(os.path.samestat(path.lstat(), identity), '文件已被其他程序替换')
    except BaseException:
        rollback(dest, identity)
        raise
    return identity


def convert(value, src, dst, places=2):
    for units in UNITS:
        if src in units and dst in units:
            n = Decimal(str(value))
            check(n.is_finite() and n > 0 and 0 <= places <= 10, '尺寸、重量或精度无效')
            result = (n * Decimal(units[src]) / Decimal(units[dst])).quantize(
                Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
            check(result > 0, '换算后为零，需改用更高精度')
            return str(result)
    raise ValueError('单位未知或量纲不一致')


def inspect(path, archive=None, blank_ack=None):
    data = path.read_bytes()
    wb = load_workbook(io.BytesIO(data), read_only=True)
    info = dict(sha256=digest(data), sheets={}, occupied={})
    for ws in wb.worksheets:
        ws.reset_dimensions()
        last = count = 0
        for i, row in enumerate(ws.iter_rows(values_only=True), 1):
            if any(v is not None for v in row):
                last, count = i, count + 1
        info['occupied'][ws.title] = dict(last_row=last, populated_rows=count, visibility=ws.sheet_state)
        info['sheets'][ws.title] = {
            str(i): {letter(j): v for j,v in enumerate(row,1) if v is not None}
            for i,row in enumerate(ws.iter_rows(max_row=10, values_only=True),1) if any(v is not None for v in row)}
    wb.close()
    if archive is not None:
        check(len(archive) == 2, '归档需提供站点和商品类型，例如：inspect 模板.xlsx US PRODUCT_TYPE')
        check(blank_ack == info['sha256'], '请核对全表含隐藏区域为空白模板后提供 --blank-ack 与完整哈希')
        site, product = archive
        check(site in ('US','DE') and re.fullmatch('[A-Z0-9_]+', product), '站点或类型无效')
        dest = HOME/'templates'/site/product/(digest(data)+path.suffix.lower())
        check(not dest.is_symlink() and dest.resolve().is_relative_to(HOME.resolve()), '归档链接异常')
        if not dest.exists():
            save(dest, data)
        check(digest(dest.read_bytes()) == digest(data), '缓存冲突')
        info['cache'] = str(dest)
    return info


def target(z, name):
    book = minidom.parseString(z.read('xl/workbook.xml'))
    sid, = [s.getAttributeNS(REL,'id') for s in book.getElementsByTagNameNS(NS,'sheet')
            if s.getAttribute('name') == name and s.getAttribute('state') in ('','visible')]
    rels = minidom.parseString(z.read('xl/_rels/workbook.xml.rels'))
    uri, = [r.getAttribute('Target') for r in rels.getElementsByTagNameNS('*','Relationship')
            if r.getAttribute('Id') == sid and r.getAttribute('Type').endswith('/worksheet')]
    return posixpath.normpath(posixpath.join('xl',uri)).lstrip('/')


def patch(xml, edits):
    doc = minidom.parseString(xml)
    table, = doc.getElementsByTagNameNS(NS,'sheetData')
    check(not table.prefix, '不支持带前缀的工作表')
    def node(parent, tag, number, attr):
        pos = 0
        for child in parent.childNodes:
            if child.nodeType != child.ELEMENT_NODE:
                continue
            if child.localName != tag:
                break
            ref = child.getAttribute('r')
            if ref:
                pos = int(ref) if tag == 'row' else index(re.match('[A-Z]+',ref)[0])
            else:
                pos += 1
            if pos == number:
                if not ref:
                    child.setAttribute('r', attr)
                return child
            if pos > number:
                break
        else:
            child = None
        element = doc.createElementNS(NS, tag)
        element.setAttribute('r',attr)
        parent.insertBefore(element,child)
        return element
    for addr,(v,kind) in edits.items():
        col,num = re.fullmatch('([A-Z]+)([0-9]+)',addr).groups()
        row = node(table,'row',int(num),num)
        c = node(row,'c',index(col),addr)
        check(not c.getElementsByTagNameNS(NS,'f') and not c.getElementsByTagNameNS(NS,'v')
              and not c.getElementsByTagNameNS(NS,'t'), '非空或公式 '+addr)
        c.setAttribute('t', 'n' if kind=='number' else 'inlineStr')
        el = doc.createElementNS(NS,'v' if kind=='number' else 'is')
        c.insertBefore(el,c.firstChild)
        if kind!='number':
            el = el.appendChild(doc.createElementNS(NS,'t'))
            el.setAttribute('xml:space','preserve')
        el.appendChild(doc.createTextNode(v if kind=='number' else normalize_newlines(v)))
    # Streaming readers respect the declared extent even if later rows exist.
    dimensions = doc.getElementsByTagNameNS(NS, 'dimension')
    if dimensions and edits:
        dim, = dimensions
        left, top, right, bottom = range_boundaries(dim.getAttribute('ref'))
        for address in edits:
            col, row, _, _ = range_boundaries(address)
            left, top = min(left, col), min(top, row)
            right, bottom = max(right, col), max(bottom, row)
        dim.setAttribute('ref', f'{letter(left)}{top}:{letter(right)}{bottom}')
    return doc.toxml(encoding='utf-8')


# Template enumerations must agree with the requested operation, even when
# the plan and row repeat the same mistaken code.
ACTIONS = {
    "new": {"new", "create", "update", "createorreplace", "erstellen", "aktualisieren", "neuanlage"},
    "full": {"full", "update", "createorreplace", "aktualisieren", "vollständigeaktualisierung"},
    "partial": {"partial", "partialupdate", "teilaktualisierung", "teilweiseaktualisierung"},
}
ROLES = {"parent": {"parent", "eltern", "elternartikel", "übergeordnet"},
         "child": {"child", "kind", "kindartikel", "untergeordnet"}}
INVALID_XML = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')


def code(value):
    return re.sub(r"[\s_-]", "", value.casefold())


def validate_cell(ws, addr, spec, key, value, warnings):
    bad = INVALID_XML.search(value)
    if bad:
        raise ValueError(f'{addr} 第 {bad.start()+1} 字符不符合 XML')
    kind = spec.get('kind','text')
    check(kind in ('text','number'), '字段类型未知 '+addr)
    name = re.sub(r'[^a-z0-9]+', '_', spec['id'].lower())
    if kind == 'number':
        check(key not in ('sku','parent_sku','asin','upc','ean','gtin','isbn') and
              not re.search(r'sku|asin|upc|ean|gtin|isbn|product_?id|external_?identifier|barcode',name),
              '商品编号必须使用文本 '+addr)
        check(re.fullmatch(r'-?[0-9]+(?:[.][0-9]+)?', value), '数字格式错误 '+addr)
        n = Decimal(value)
        check(not spec.get('integer') or n == int(n), '必须是整数 '+addr)
        for k in ('min','max'):
            if k in spec:
                bound = Decimal(str(spec[k]))
                check(bound.is_finite() and (n >= bound if k == 'min' else n <= bound),
                      '数值超出限制 '+addr)
    if re.search(r'(?:^|_)(?:weight|length|width|height|depth)(?:$|_)',name+'_'+key) and 'unit' not in name:
        check(re.fullmatch(r'\d+(?:\.\d+)?', value) and Decimal(value) > 0, '重量或尺寸必须为正数 '+addr)
    for rule in ws.data_validations.dataValidation:
        if addr not in rule or not rule.type:
            continue
        f = str(rule.formula1 or '')
        if rule.type == 'list' and f.startswith('"') and f.endswith('"'):
            check(value in next(csv.reader([f[1:-1]])), '不在模板列表 '+addr)
        elif rule.type in ('whole','decimal','textLength'):
            op = rule.operator or 'between'
            bounds = [f, str(rule.formula2)] if op in ('between','notBetween') else [f]
            if not all(re.fullmatch(r'-?\d+(?:\.\d+)?', b) for b in bounds):
                warnings.add('需手动核对模板公式 '+addr)
                continue
            if rule.type != 'textLength':
                check(re.fullmatch(r'-?\d+(?:\.\d+)?', value), '模板要求数值 '+addr)
            n = Decimal(value) if rule.type != 'textLength' else len(value)
            check(rule.type != 'whole' or n == int(n), '模板要求整数 '+addr)
            a, b = Decimal(bounds[0]), Decimal(bounds[-1])
            check(dict(between=a<=n<=b, notBetween=not a<=n<=b, equal=n==a, notEqual=n!=a,
                       lessThan=n<a, lessThanOrEqual=n<=a, greaterThan=n>a, greaterThanOrEqual=n>=a).get(op),
                  '超出模板范围 '+addr)
        else:
            warnings.add('模板复杂验证未自动核实 '+addr)
    return kind


# Names from flat files and attribute-based templates. Match the field, not
# the human-readable header or a value copied back through the same mapping.
IDENTITY_FIELDS = {
    'sku': {'sku', 'item_sku', 'seller_sku', 'contribution_sku'},
    'action': {'action', 'update_delete', 'listing_action', 'record_action'},
    'parent_sku': {'parent_sku', 'parent_item_sku'},
}


def check_machine_field(key, machine, site):
    field = re.split(r'[\[.#]', machine.strip().lower().removeprefix('::'), 1)[0]
    if field == 'child_parent_sku_relationship' and '.parent_sku' in machine.lower():
        field = 'parent_sku'
    for name, aliases in IDENTITY_FIELDS.items():
        check((key == name) == (field in aliases), '关键机器字段不匹配 '+key+' / '+machine)
    market = {'US': 'ATVPDKIKX0DER', 'DE': 'A1PA6795UKMFR9'}[site]
    for found in re.findall(r'\bmarketplace_id\s*=\s*([A-Z0-9]+)', machine, re.I):
        check(found.upper() == market, '站点与机器字段不匹配 '+machine)


def plan(data, p, warnings=None):
    warnings = set() if warnings is None else warnings
    check(p['sha256']==digest(data) and p['site'] in ('US','DE') and p['product'], '模板不匹配')
    mode = p['mode']
    check(mode in ('new','full','partial') and p['rows'], '需明确操作及商品')
    wb = load_workbook(io.BytesIO(data))
    check(p['sheet'] in [s.title for s in wb.worksheets] and wb[p['sheet']].sheet_state=='visible',
          '目标工作表不存在或被隐藏')
    ws = wb[p['sheet']]
    if wb.calculation and wb.calculation.calcMode == 'manual':
        warnings.add('手动计算模式，请打开副本重算并验收公式')
    with ZipFile(io.BytesIO(data)) as z:
        if any(re.search(rb'<(?:\w+:)?f[ >\/]', z.read(n)) for n in z.namelist()
               if n.startswith('xl/worksheets/') and n.endswith('.xml')):
            warnings.add('仅校验写入值，公式缓存需在副本中重新计算并检查')
    h, start = p['header'], p['start']
    check(1 <= h < start and not ws.protection.sheet, '表头、起始行或保护状态异常')
    for ref in [ws.auto_filter.ref, *(t.ref for t in ws.tables.values())]:
        if ref:
            _, top, _, bottom = range_boundaries(ref)
            if top <= start and start + len(p['rows']) - 1 > bottom:
                warnings.add('新增行超出表或筛选范围 '+ref+'，请确认允许追加')
    cols = p['columns']
    check(len({x['col'] for x in cols.values()})==len(cols), '重复映射')
    for key,spec in cols.items():
        col = spec['col']
        check(re.fullmatch('[A-Z]{1,3}',col) and spec['id'] and
              ws[col+str(h)].value==spec['id'], '表头不符 '+key)
        check_machine_field(key, spec['id'], p['site'])
    edits, skus = {}, {}
    for i,row in enumerate(p['rows'],start):
        values = row['values']
        role = row['role']
        required = set(row['required']) | {'sku','action'}
        check(role in ('single','parent','child'), '未知商品结构')
        if role!='single' and mode!='partial':
            required.update(['relationship','theme'])
            if role=='child':
                required.add('parent_sku')
        check(required <= values.keys(), '缺少 '+str(required-values.keys()))
        check(values.keys() <= required | set(p['requested']), '包含未授权选填项')
        check(values['action']==p['actions'][mode] and values['action'], '操作不匹配')
        check(code(values['action']) in ACTIONS[mode], '未核实或不允许的操作')
        if role != 'child':
            check('parent_sku' not in values, '非子体不应填写父体 SKU')
        if 'relationship' in values:
            check(code(values['relationship']) in ROLES.get(role,set()), '父子关系与实际枚举不符')
        sku = values['sku']
        check(sku.strip()==sku and sku and sku.casefold() not in skus, 'SKU重复或异常')
        skus[sku.casefold()] = row
        check(not ws.row_dimensions[i].hidden, '隐藏行')
        check(not any(c.value is not None for c in ws[i]), '预填或公式行，需核对 '+str(i))
        for k,v in values.items():
            spec = cols[k]
            addr = spec['col']+str(i)
            for dim in ws.column_dimensions.values():
                if dim.hidden and (dim.min or index(dim.index)) <= index(spec['col']) <= (dim.max or index(dim.index)):
                    warnings.add('写入隐藏列 '+spec['col']+'，请确认用途')
            source = row['sources'].get(k)
            check(isinstance(source,str) and source.strip() and isinstance(v,str) and v.strip() and len(v)<=32767,
                  '字段缺值或无依据 '+k)
            check(addr not in ws.merged_cells and ('allowed' not in spec or v in spec['allowed']), '合并或枚举不符 '+addr)
            kind = validate_cell(ws,addr,spec,k,v,warnings)
            edits[addr]=(v,kind)
    combinations = set()
    for row in skus.values():
        v = row['values']
        if row['role']=='child' and 'parent_sku' in v:
            parent = v['parent_sku']
            check(parent.casefold() != v['sku'].casefold(),'子体不得引用自身')
            axes = p.get('variation_fields', [])
            if axes:
                check(all(k in v for k in axes), '变体属性不全')
                key = (parent, tuple(v[k].strip().casefold() for k in axes))
                check(key not in combinations, '重复变体组合')
                combinations.add(key)
            else:
                warnings.add('未指定 variation_fields，请人工核对变体组合唯一性')
            match = skus.get(parent.casefold())
            check((match and match['role']=='parent' and match['values']['sku']==parent and
                   match['values'].get('theme')==v.get('theme')) or
                  (not match and parent in p.get('existing_parents',[])), '父体缺失或主题冲突')
    wb.close()
    return edits


def differences(data, sheet, edits):
    wb = load_workbook(io.BytesIO(data))
    ws = wb[sheet]
    errors = {}
    for addr,(value,kind) in edits.items():
        cell = ws[addr]
        ok = (cell.data_type=='n' and cell.value is not None and Decimal(str(cell.value))==Decimal(value)
              if kind=='number' else cell.data_type=='s' and isinstance(cell.value, str)
              and normalize_newlines(cell.value)==normalize_newlines(value))
        if not ok:
            errors[addr] = dict(expected=value, actual=cell.value, suggestion='核对单位或精度' if kind=='number' else '核对字段映射、原文和文本格式')
    wb.close()
    return errors


def build(data, sheet, edits):
    buf = io.BytesIO()
    with ZipFile(io.BytesIO(data)) as src:
        name = target(src,sheet)
        check(len(set(src.namelist()))==len(src.namelist()) and
              not any(n.startswith('_xmlsignatures/') for n in src.namelist()), '重复或签名文件')
        with ZipFile(buf,'w') as dst:
            for item in src.infolist():
                content = src.read(item)
                if item.filename == name:
                    dst.writestr(fresh_zip_info(item), patch(content, edits))
                else:
                    dst.writestr(fresh_zip_info(item), content)
    result = buf.getvalue()
    with ZipFile(io.BytesIO(result)) as z, ZipFile(io.BytesIO(data)) as orig:
        check(not z.testzip() and all(z.read(n)==orig.read(n) for n in z.namelist() if n!=name), '文件结构异常')
    stream = load_workbook(io.BytesIO(result), read_only=True)
    try:
        ws = stream[sheet]
        for addr in edits:
            col, row, _, _ = range_boundaries(addr)
            check((ws.max_row is None or row <= ws.max_row) and
                  (ws.max_column is None or col <= ws.max_column), '只读范围遗漏 '+addr)
    finally:
        stream.close()
    errors = differences(result,sheet,edits)
    check(not errors,dump(errors))
    return result


def check_cards(p, cards, writing):
    """Compare only the explicitly mapped source fields, by SKU and card identity."""
    summary = {}
    seen = set()
    for row in p['rows']:
        if 'notion' not in row:
            continue
        sku = row['values']['sku']
        link = row['notion']
        check(isinstance(cards, dict) and sku in cards, '缺少最新卡片检查结果 '+sku)
        card = cards[sku]
        check(card['site']==p['site'] and card['page_id']==link['page_id']
              and card['variant']==link['variant'] and card['snapshot']==link['snapshot'],
              '卡片、站点、变体或原文已变，请重新核对 '+sku)
        check(re.fullmatch('[0-9a-f]{32}', link['page_id']) and
              re.fullmatch('[0-9a-f]{64}', link['snapshot']), '无效卡片标识')
        check(card.get('seller_sku') == sku, '最新赛狐 SKU 缺失或不匹配 '+sku)
        identity = (card['site'],card['page_id'],str(card['variant']).strip().casefold())
        check(identity not in seen,'同一卡片变体重复绑定')
        seen.add(identity)
        mapping = link['fields']
        check(isinstance(mapping, dict) and mapping, '缺少卡片字段映射 '+sku)
        fields = card['fields']
        for key, source in mapping.items():
            check(key in row['values'] and key not in ('sku','action','parent_sku'),
                  '卡片映射超出计划 '+key)
            machine = p['columns'][key]['id'].lower()
            aliases = {'item_name':'title','generic_keyword':'st','generic_keywords':'st','search_terms':'st',
                       'product_description':'description','terms':'st','keywords':'st'}
            field = machine.split('[')[0]
            expected = aliases.get(field, field)
            if field.startswith(('bullet_point','bullet','point')):
                order = re.search(r'(?:#|point_?|bullet_?)([1-5])(?:$|[.\[])',machine)
                check(order,'五点字段缺少可核实序号 '+key)
                expected = 'bullet'+order[1]
            check(expected == source or (expected == 'description' and source == 'description_code'),
                  '卡片字段语义与机器字段不一致 '+key)
            if re.fullmatch('bullet[1-5]', source):
                bullets = fields.get('bullets', [])
                check(len(bullets)==5, '需核实五点顺序 '+sku)
                value = bullets[int(source[-1])-1]
            else:
                check(source in ('title','highlights','description','description_code','st'),
                      '未知文案来源 '+source)
                value = fields.get(source)
            check(value and value==row['values'][key], '卡片原文不匹配 '+sku+' '+key)
        status = card['st_status'] if 'st' in mapping.values() else 'unused'
        if 'st' in mapping.values():
            check(status in ('current','unverified','source_changed','st_edited'), '搜索词状态未知或缺失')
        if writing and status not in ('unused', 'current'):
            check(link.get('st_ack')==status, 'ST 状态未确认 '+sku+' '+status)
        summary[sku] = dict(page_id=link['page_id'], variant=link['variant'], st_status=status)
    check(cards is None or set(cards)==set(summary), '卡片与计划 SKU 不匹配')
    return summary


def run(a):
    if a.command=='convert':
        return convert(*a.args)
    if a.command=='sku':
        check(1<=len(a.args)<=2 and all(re.fullmatch('[a-zA-Z]+',w) for w in a.args),'提供一两个英文词')
        base = ''.join(w.capitalize() for w in a.args)
        return [base,base+a.profile.get('sku_suffix','-P')]
    if a.command=='inspect':
        check(len(a.args) in (1, 3), '用法：inspect 模板路径 [US|DE PRODUCT_TYPE]')
        return inspect(Path(a.args[0]),a.args[1:] or None,getattr(a,'blank_ack',None))
    if a.command=='profile':
        return a.profile
    expected_args = 2 if a.command == 'review' else 3
    check(len(a.args) == expected_args, f'用法：{a.command} 参数数量应为 {expected_args}')
    template, request, *extra = map(Path,a.args)
    data = template.read_bytes()
    raw = request.read_bytes()
    p = json.loads(raw)
    token = digest(raw)[:12]
    warnings = set()
    edits = plan(data,p,warnings)
    if a.command=='diagnose':
        result, = extra
        return dict(differences=differences(result.read_bytes(),p['sheet'],edits),
                    scope='仅比较计划单元格。另核对原始资料、后台处理报告和未计划的改动。')
    check(type(p.get('unresolved')) is list, '需明确列出未决事项')
    issues = list(p['unresolved'])
    baseline = p.get('baseline_review')
    if p['mode']=='full' and not (isinstance(baseline,str) and baseline.strip()):
        issues.append('完整更新缺少有效基线')
    unconfirmed = sorted(warnings - set(p.get('acknowledged_warnings', [])))
    issues.extend(unconfirmed)
    report = dict(review=None,mode=p['mode'],sheet=p['sheet'],cells=edits,
                  site=p['site'],store=p.get('store'),product=p['product'],
                  roles=[row['role'] for row in p['rows']],unresolved=issues,
                  baseline_review=baseline,warnings=sorted(warnings),
                  privacy='仅保存至本人可访问的目录，Windows 请复核继承权限')
    cards = json.loads(Path(a.cards).read_bytes()) if getattr(a,'cards',None) else None
    checked = check_cards(p, cards, a.command=='write')
    if checked:
        report['cards'] = checked
    for sku, source in checked.items():
        status = source['st_status']
        if status not in ('unused','current'):
            row = next(r for r in p['rows'] if r['values']['sku']==sku)
            if row['notion'].get('st_ack') != status:
                issues.append('需确认 ST 状态 '+sku)
    report['ready'] = not issues
    if not issues:
        report['review'] = token
    if a.command=='review':
        return report
    check(not issues,'尚未解决 '+dump(issues))
    check(a.approve==token and a.mode==p['mode'] and not p['unresolved'], '确认失效或仍有待确认项')
    check(p['mode']!='full' or (a.full_ack and p.get('baseline_review')), '完整更新需基线与二次确认')
    out, = extra
    audit = out.with_suffix('.audit.json')
    check(out.suffix.lower()==template.suffix.lower() in ('.xlsx','.xlsm'), '保留原扩展名')
    check(not out.exists() and not audit.exists(), '目标或审计文件已存在')
    result = build(data,p['sheet'],edits)
    audit_bytes = dump(dict(plan=p,report=report,output_sha256=digest(result))).encode('utf-8')
    # Publish the hash-bound audit first. An interrupted write can never
    # leave an apparently complete draft with no audit record.
    check(not out.is_symlink() and not audit.is_symlink(), '输出路径不能是链接')
    identity = save(audit,audit_bytes)
    try:
        save(out,result)
    except BaseException:
        # Ctrl-C may arrive after save() has published the complete draft.
        # Preserve its audit unless the draft is known to be absent.
        try:
            out.lstat()
        except FileNotFoundError:
            rollback(audit, identity)
        raise
    return dict(draft=out,audit=audit,verified=len(edits))


if __name__=='__main__':
    _configure_utf8_streams()
    cli = argparse.ArgumentParser()
    cli.add_argument('command',choices='convert sku profile inspect review write diagnose'.split())
    cli.add_argument('args',nargs='*')
    cli.add_argument('--cards', help='Fresh Notion inspection results keyed by SKU')
    cli.add_argument('--approve')
    cli.add_argument('--blank-ack')
    cli.add_argument('--mode')
    cli.add_argument('--full-ack',action='store_true')
    args = cli.parse_args()
    profile = HOME/'profile.json'
    args.profile = json.loads(profile.read_bytes()) if profile.exists() else {}
    print(dump(run(args)))
