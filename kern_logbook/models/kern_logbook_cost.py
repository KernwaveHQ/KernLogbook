from odoo import fields, models


class KernLogbookCost(models.Model):
    _name = 'kern.logbook.cost'
    _description = 'Vehicle Cost'
    _inherit = ['kern.logbook.entry', 'mail.thread']
    _order = 'date desc, id desc'
    _rec_name = 'kind'

    kind = fields.Selection([
        ('fuel', 'Fuel and Oil'),
        ('repair', 'Repairs and Maintenance'),
        ('insurance', 'Insurance'),
        ('licence', 'Licence'),
        ('finance', 'Lease or Finance'),
        ('toll', 'Tolls and Parking'),
        ('other', 'Other'),
    ], 'Type', required=True, default='fuel', tracking=True)
    amount = fields.Monetary(required=True, tracking=True)
    litres = fields.Float(digits=(16, 2))
    odometer = fields.Float(digits=(16, 1), aggregator=None)
    supplier = fields.Char()
    note = fields.Char('Notes')
    slip = fields.Image('Slip', max_width=1920, max_height=1920)

    _amount_positive = models.Constraint('CHECK(amount >= 0)', 'The amount cannot be negative.')
