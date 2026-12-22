from odoo import fields, models


class KernLogbookRoute(models.Model):
    """ A drive made often, to fill in a trip with one choice. """
    _name = 'kern.logbook.route'
    _description = 'Saved Route'
    _order = 'sequence, name, id'

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    user_id = fields.Many2one('res.users', 'Driver', required=True, default=lambda self: self.env.user, index=True)
    origin = fields.Char('From', required=True)
    destination = fields.Char('To', required=True)
    distance = fields.Float('Kilometres', digits=(16, 1))
    trip_type = fields.Selection([('business', 'Business'), ('private', 'Private')], required=True, default='business')
    partner_id = fields.Many2one('res.partner', 'Customer')
    reason = fields.Char()

    def action_log_trip(self):
        """ Open a new trip filled in from the route """
        self.ensure_one()
        return {
            'name': self.env._('New Trip'),
            'type': 'ir.actions.act_window',
            'res_model': 'kern.logbook.trip',
            'view_mode': 'form',
            'context': {'default_route_id': self.id},
        }
