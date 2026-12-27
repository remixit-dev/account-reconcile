# Copyright 2026 Tecnativa - Víctor Martínez
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).
from odoo import SUPERUSER_ID, Command, api
from odoo.tools.sql import SQL, column_exists, table_exists

# Column in 18.0 => field in res.company
FIELDS = {
    "past_months_limit": "reconcile_invoices_past_months_limit",
    "auto_reconcile": "reconcile_invoices_auto_reconcile",
    "unique_matching": "reconcile_invoices_unique_matching",
    "match_partner": "reconcile_invoices_match_partner",
}
TEXT_COLUMNS = [
    "match_text_location_label",
    "match_text_location_note",
    "match_text_location_reference",
]
# (relation table, column) in 18.0 => field in res.company
M2M_FIELDS = {
    (
        "account_reconcile_model_res_partner_rel",
        "res_partner_id",
    ): "reconcile_invoices_match_partner_ids",
    (
        "account_reconcile_model_res_partner_category_rel",
        "res_partner_category_id",
    ): "reconcile_invoices_match_partner_category_ids",
}


def migrate(cr, version):
    """Recover the configuration of the 18.0 invoice matching models. Their columns
    and tables may be missing, as they depend on the modules that were installed and
    on the database cleanup."""
    if not column_exists(cr, "account_reconcile_model", "rule_type"):
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    cr.execute(
        """
        SELECT DISTINCT ON (company_id) *
        FROM account_reconcile_model
        WHERE rule_type = 'invoice_matching' AND active
        ORDER BY company_id, sequence, id
        """
    )
    for row in cr.dictfetchall():
        vals = {FIELDS[column]: row[column] for column in FIELDS if column in row}
        text_values = [row[column] for column in TEXT_COLUMNS if column in row]
        if text_values:
            vals["reconcile_invoices_match_text"] = any(text_values)
        for (table, column), field in M2M_FIELDS.items():
            if not table_exists(cr, table):
                continue
            cr.execute(
                SQL(
                    "SELECT %s FROM %s WHERE account_reconcile_model_id = %s",
                    SQL.identifier(column),
                    SQL.identifier(table),
                    row["id"],
                )
            )
            vals[field] = [Command.set([rel[0] for rel in cr.fetchall()])]
        env["res.company"].browse(row["company_id"]).write(vals)
