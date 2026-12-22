from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    kern_logbook_expense_product_id = fields.Many2one(
        related='company_id.kern_logbook_expense_product_id', readonly=False)
