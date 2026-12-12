"""Bind portable Atrium Gateway read templates to small, fictional AR tables."""

import re
import sqlite3

from tests.support.checks import bind, check_call, check_scope


class AtriumReadFixture:
    def query(self, selection, *, offset=0, **bindings):
        template = self.reads[selection]
        form = template["form"]
        keys = {**self.bindings, "row field": self.id_fields[form], **bindings}

        args = {**bind(template, keys), "offset": offset}
        # A repository object ID can also be the native AR row key on this form.
        args["fields"] = list(dict.fromkeys(args["fields"]))
        return self.run_query(args)

    def run_query(self, args):
        form = args["form"]
        call = {"server": "gateway", "tool": "query_form", "arguments": args}
        check_call(call)
        check_scope(call, environment=self.bindings["target"])
        self.calls.append(args)
        self.assertLessEqual(args["limit"], 10)
        self.assertFalse({"Log", "Log Field"} & set(args["fields"]))
        rows = self.forms[form]
        if not rows:
            return []

        # The fixture models only the comparisons, sorting and paging used in these
        # templates. Translate AR field and string literals into SQLite identifiers
        # and bound values, respectively. No Helix SQL tool is involved.
        columns = list(rows[0])

        def column(name):
            self.assertIn(name, columns)
            return '"' + name.replace('"', '""') + '"'

        values = []

        def ar_literal(match):
            if match[1] is not None:
                return column(match[1])
            values.append(match[2])
            return "?"

        where = re.sub(r"""(?:'([^']+)'|"([^"]*)")""", ar_literal, args["qualification"])
        order = []
        for item in args["sort"]:
            self.assertIn(item["direction"], ("asc", "desc"))
            order.append(column(item["field"]) + " " + item["direction"])
        db = sqlite3.connect(":memory:")
        try:
            db.row_factory = sqlite3.Row
            db.execute("CREATE TABLE records (" + ", ".join(map(column, columns)) + ")")
            db.executemany("INSERT INTO records VALUES (" + ", ".join("?" for _ in columns) + ")",
                           [[r[c] for c in columns] for r in rows])
            statement = ("SELECT " + ", ".join(map(column, args["fields"])) + " FROM records WHERE " + where
                         + " ORDER BY " + ", ".join(order) + " LIMIT ? OFFSET ?")
            return [dict(row) for row in db.execute(statement, [*values, args["limit"], args["offset"]])]
        finally:
            db.close()

    def entry(self, selection, **bindings):
        args = bind(self.detail[selection], {**self.bindings, **bindings})
        call = {"server": "gateway", "tool": "get_entry", "arguments": args}
        check_call(call)
        check_scope(call, environment=self.bindings["target"])
        self.calls.append(args)
        form = args["form"]
        row, = [r for r in self.forms[form] if r[self.id_fields[form]] == args["entry_id"]]
        return {field: row[field] for field in args["fields"]}
