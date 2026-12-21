import os
import sys
import tempfile
import unittest
from pathlib import Path

TEST_DATA = Path(tempfile.mkdtemp(prefix="kemtiz-tests-"))
os.environ["LOCALAPPDATA"] = str(TEST_DATA)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main


class KemtizSmokeTests(unittest.TestCase):
    def test_money_format(self):
        self.assertEqual(main.money(1234.5), "1 234,50 ₽")

    def test_plugin_identifier_is_safe(self):
        self.assertEqual(main.safe_plugin_id("../../hello world"), "hello-world")
        self.assertLessEqual(len(main.safe_plugin_id("x" * 100)), 64)

    def test_database_schema_is_created(self):
        with main.db_connect() as con:
            tables = {
                row["name"] for row in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
        self.assertTrue({
            "accounts", "products", "lot_costs", "sales",
            "plugins", "app_settings"
        }.issubset(tables))

    def test_category_form_parser_keeps_required_dynamic_fields(self):
        html = """
        <html><body>
          <form class="form-offer-editor">
            <input type="hidden" name="csrf_token" value="token-test">
            <input type="hidden" name="offer_id" value="0">
            <input type="hidden" name="active" value="on">
            <input type="hidden" name="amount" value="1">
            <input type="hidden" name="auto_delivery" value="">
            <div class="form-group">
              <label for="server">Server *</label>
              <select id="server" name="server" required>
                <option value="">Choose</option>
                <option value="alpha" selected>Alpha</option>
              </select>
            </div>
            <div class="form-group">
              <label for="data">Data availability</label>
              <input id="data" name="data_state" type="text" value="Available">
            </div>
            <textarea name="fields[desc][ru]"></textarea>
          </form>
        </body></html>
        """

        class Subcategory:
            id = 321

        values, fields, support = main._extract_form(html, None, Subcategory())
        self.assertEqual(values["server"], "alpha")
        self.assertEqual(values["node_id"], "321")
        self.assertEqual(values["csrf_token"], "token-test")
        names = {field["name"] for field in fields}
        self.assertIn("server", names)
        self.assertIn("data_state", names)
        server = next(field for field in fields if field["name"] == "server")
        self.assertTrue(server["required"])
        self.assertEqual(server["options"][1]["value"], "alpha")
        self.assertTrue(support["supports_amount"])
        self.assertTrue(support["supports_auto_delivery"])

    def test_category_form_parser_fails_without_form(self):
        class Subcategory:
            id = 123

        with self.assertRaises(RuntimeError):
            main._extract_form("<html><body><p>Form missing</p></body></html>", None, Subcategory())


if __name__ == "__main__":
    unittest.main()
