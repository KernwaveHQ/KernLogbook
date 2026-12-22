from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    kern_logbook_first_month = fields.Selection(related='company_id.kern_logbook_first_month', readonly=False)
