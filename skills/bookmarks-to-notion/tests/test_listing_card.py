import json
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import listing_card as card


def toggle(label, value=""):
    body = "\n\n" + value if value else ""
    return f'<toggle heading="h2">\n{label}{body}\n</toggle>'


def template(legacy=False):
    labels = ["标题-200字符"] if legacy else ["标题-75字符", "亮点-125字符"]
    labels += ["五点-500字符", "描述（限制 2000）", "描述代码", "ST-250字符"]
    return "\n\n".join(["# Listing:", *map(toggle, labels), "# 链接:", toggle("链接", "keep")])


DRAFT = dict(title="Kitchen Rack", highlights="Two shelves", bullets=list("abcde"),
             description="Line 1\nLine 2")


class CardTest(unittest.TestCase):
    def test_unknown_versions_fences_and_incorrect_st_size(self):
        for label in ("Description - Alternate", "描述（DE）", "描述（版本二）"):
            with self.assertRaises(ValueError):
                card.parse(template().replace("描述（限制 2000）", label))
        for body in ("~~old~~", "*old*"):
            self.assertIn("title", card.parse(template().replace(toggle("标题-75字符"),
                                                                 toggle("标题-75字符", body)))[2])
        fence = "\x60" * 3
        text = template().replace(toggle("描述（限制 2000）"), toggle("描述（限制 2000）", fence + "\n# Listing\n" + fence))
        self.assertIn("st", card.parse(text)[0])
        for st, count in (("测试", 2), ("a" * 250, 250)):
            with self.assertRaises(ValueError):
                self.apply("st", {"st": st}, fit=dict(search_terms=st, amazon_counted_bytes=count,
                                                      limit_exclusive=999))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name)
        self.data = dict(site="US", page_id=uuid4().hex, content=template(), variant="A")

    def run_card(self, action="inspect", **kwargs):
        return card.run(action, {**self.data, **kwargs}, self.cache)

    def apply(self, scope="full_listing", draft=DRAFT, **kwargs):
        plan = self.run_card("plan", snapshot=self.run_card()["snapshot"],
                             draft=draft, scope=scope, **kwargs)
        for update in plan["content_updates"]:
            self.data["content"] = self.data["content"].replace(
                update["old_str"], update["new_str"], 1)
        self.run_card("verify", scope=scope, receipt=plan["receipt"])
        return plan

    def test_inspection_tracks_page_sku_separately_from_row_key(self):
        def inspect(sku):
            props = json.dumps({"赛狐 SKU": sku}, ensure_ascii=False)
            return self.run_card(content=f"<properties>{props}</properties><content>{template()}</content>")
        first = inspect("000012")
        self.assertEqual(first["seller_sku"], "000012")
        self.assertNotEqual(first["snapshot"], inspect("000013")["snapshot"])
        self.assertIsNone(self.run_card(seller_sku="row-key")["seller_sku"])
        with self.assertRaises(ValueError):
            self.run_card(properties={"赛狐SKU": "other"},
                          content='<properties>{"赛狐 SKU":"000012"}</properties><content>' + template() + '</content>')

    def test_end_to_end_and_fingerprint(self):
        self.apply()
        self.assertEqual(self.apply()["content_updates"], [])
        self.assertIn(toggle("链接", "keep"), self.data["content"])
        self.assertEqual(self.run_card()["st_status"], "missing")
        self.assertFalse(list(self.cache.iterdir()))
        fit = dict(search_terms="storage", amazon_counted_bytes=7, limit_exclusive=250)
        self.apply("st", {"st": "storage"}, fit=fit)
        self.assertEqual(self.run_card()["st_status"], "current")
        self.assertEqual(self.run_card(variant="B")["st_status"], "unverified")
        self.assertEqual(self.run_card(site="DE")["st_status"], "unverified")
        self.assertEqual(self.run_card(page_id=uuid4().hex)["st_status"], "unverified")
        for old, new, status in [("storage", "other", "st_edited"), ("Line 1", "Text", "current"),
                                 ("Kitchen", "Desk", "source_changed"),
                                 ("\n\nb\n\n", "\n\nB\n\n", "source_changed")]:
            self.assertEqual(self.run_card(content=self.data["content"].replace(old, new))["st_status"], status)
        payload = json.loads(next(self.cache.iterdir()).read_text(encoding="utf-8"))
        self.assertEqual(set(payload), {"title", "bullets", "st"})
        self.assertTrue(all(len(value) == 64 for value in payload.values()))

    def test_conflicts_and_missing_input(self):
        initial = self.run_card()
        with self.assertRaises(ValueError):
            self.apply("st", {"st": "storage"})
        self.apply()
        with self.assertRaises(ValueError):
            self.run_card("plan", scope="full_listing", draft=DRAFT, snapshot=initial["snapshot"])
        with self.assertRaises(ValueError):
            self.run_card("verify", scope="st", receipt="stale")
        with self.assertRaises(ValueError):
            self.apply("st", {"st": "wrong"}, fit={"search_terms": "expected"})
        self.assertFalse(list(self.cache.iterdir()))

    def test_old_layout_and_limited_scope(self):
        self.data["content"] = template(True)
        copy = {"title": "Rack", "highlights": "2 shelves"}
        with self.assertRaises(ValueError):
            self.apply("title_highlights", copy)
        self.apply("title_highlights", copy, add_highlights=True)
        self.assertEqual(self.run_card()["fields"]["bullets"], [])
        self.assertEqual(self.data["content"].count("亮点-125字符"), 1)
        self.assertIn(toggle("描述代码"), self.data["content"])

    def test_ambiguous_or_wrong_page(self):
        for text in (template() + "\n" + template(),
                     template().replace("亮点-125字符", "标题"),
                     template().replace("标题-75字符", "标题与亮点"),
                     template().replace("标题-75字符", "标题（含亮点）"),
                     '<page url="https://app.notion.com/p/' + uuid4().hex + '"><content>' +
                     template() + '</content></page>'):
            with self.assertRaises(ValueError):
                self.run_card(content=text)

    def test_format_and_injection(self):
        self.apply(draft={**DRAFT, "title": "Grün & Weiß [pair]"})
        self.assertEqual(self.run_card()["fields"]["title"], "Grün & Weiß [pair]")
        for draft in ({**DRAFT, "title": "</toggle>"}, {**DRAFT, "bullets": ["one"]},
                      {**DRAFT, "st": "unauthorized"}):
            with self.assertRaises(ValueError):
                self.apply(draft=draft)
