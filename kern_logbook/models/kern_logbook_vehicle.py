from odoo import api, fields, models


class KernLogbookVehicle(models.Model):
    _name = 'kern.logbook.vehicle'
    _description = 'Logbook Vehicle'
    _inherit = ['mail.thread']
    _order = 'name, id'
    _rec_names_search = ['name', 'license_plate']
    _check_company_auto = True

    name = fields.Char(required=True, tracking=True, help='For example "White Corolla".')
    active = fields.Boolean(default=True)
    license_plate = fields.Char('Registration', tracking=True, copy=False)
    image_1920 = fields.Image('Photo', max_width=1920, max_height=1920)
    image_128 = fields.Image(related='image_1920', max_width=128, max_height=128, store=True, string='Small Photo')
    ownership = fields.Selection([
        ('own', 'Own vehicle'),
        ('company', 'Company car'),
        ('rental', 'Rental'),
        ('borrowed', 'Borrowed'),
    ], required=True, default='own', tracking=True)
    user_id = fields.Many2one(
        'res.users', 'Main Driver', default=lambda self: self.env.user, required=True, index=True, tracking=True,
        domain=[('share', '=', False)])
    driver_ids = fields.Many2many(
        'res.users', string='Other Drivers', domain=[('share', '=', False)],
        help="They can log their own trips with this vehicle.")
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    purchase_value = fields.Monetary(
        'Vehicle Value', tracking=True,
        help="What the vehicle cost, including VAT and without finance charges. Used to find its row in the cost table.")
    pays_fuel = fields.Boolean('Driver Pays All Fuel', default=True)
    pays_maintenance = fields.Boolean(
        'Driver Pays All Maintenance', default=True, help="Untick when the vehicle has a maintenance plan.")
    trip_ids = fields.One2many('kern.logbook.trip', 'vehicle_id', 'Trips')
    odometer = fields.Float('Last Odometer', digits=(16, 1), compute='_compute_odometer')
    trip_count = fields.Integer(compute='_compute_odometer')
    logbook_count = fields.Integer(compute='_compute_logbook_count')

    @api.depends('trip_ids.odometer_start', 'trip_ids.odometer_end')
    def _compute_odometer(self):
        counts = {vehicle.id: count for vehicle, count in self.env['kern.logbook.trip']._read_group(
            [('vehicle_id', 'in', self.ids)], ['vehicle_id'], ['__count'])}
        # the last reading of a shared vehicle can come from another driver
        driven = {
            vehicle.id: max(start or 0.0, end or 0.0)
            for vehicle, start, end in self.env['kern.logbook.trip'].sudo()._read_group(
                [('vehicle_id', 'in', self.ids)], ['vehicle_id'], ['odometer_start:max', 'odometer_end:max'])
        }
        readings = {
            vehicle.id: max(opening or 0.0, closing or 0.0)
            for vehicle, opening, closing in self.env['kern.logbook'].sudo()._read_group(
                [('vehicle_id', 'in', self.ids)], ['vehicle_id'], ['odometer_open:max', 'odometer_close:max'])
        }
        for vehicle in self:
            vehicle.trip_count = counts.get(vehicle.id, 0)
            vehicle.odometer = max(driven.get(vehicle.id, 0.0), readings.get(vehicle.id, 0.0))

    def _compute_logbook_count(self):
        counts = {vehicle.id: count for vehicle, count in self.env['kern.logbook']._read_group(
            [('vehicle_id', 'in', self.ids)], ['vehicle_id'], ['__count'])}
        for vehicle in self:
            vehicle.logbook_count = counts.get(vehicle.id, 0)

    @api.depends('license_plate')
    def _compute_display_name(self):
        super()._compute_display_name()
        for vehicle in self.filtered('license_plate'):
            vehicle.display_name = f'{vehicle.name} ({vehicle.license_plate})'

    @api.model
    def _get_default(self):
        """ :return: the vehicle the user drove last, else the only one they drive """
        last = self.env['kern.logbook.trip'].search(
            [('user_id', '=', self.env.uid), ('vehicle_id.active', '=', True)], limit=1)
        if last:
            return last.vehicle_id
        mine = self.search(['|', ('user_id', '=', self.env.uid), ('driver_ids', 'in', self.env.uid)], limit=2)
        return mine if len(mine) == 1 else self.browse()

    def action_open_trips(self):
        self.ensure_one()
        return {
            **self.env['ir.actions.act_window']._for_xml_id('kern_logbook.kern_logbook_trip_action'),
            'domain': [('vehicle_id', '=', self.id)],
            'context': {'default_vehicle_id': self.id},
        }

    def action_open_logbooks(self):
        self.ensure_one()
        return {
            **self.env['ir.actions.act_window']._for_xml_id('kern_logbook.kern_logbook_action'),
            'domain': [('vehicle_id', '=', self.id)],
            'context': {'default_vehicle_id': self.id},
        }
