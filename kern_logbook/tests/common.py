from odoo.tests import TransactionCase, new_test_user


class KernLogbookCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.kern_logbook_first_month = '3'
        cls.driver = new_test_user(cls.env, 'kl_driver', 'kern_logbook.group_kern_logbook_user')
        cls.other = new_test_user(cls.env, 'kl_other', 'kern_logbook.group_kern_logbook_user')
        cls.manager = new_test_user(cls.env, 'kl_manager', 'kern_logbook.group_kern_logbook_manager')
        cls.vehicle = cls.env['kern.logbook.vehicle'].create({
            'name': 'Test Car', 'license_plate': 'TEST 1', 'user_id': cls.driver.id, 'purchase_value': 280000})
        cls.env['kern.logbook.rate'].search([]).unlink()
        cls.rate = cls.env['kern.logbook.rate'].create({
            'name': 'Test 2024/25', 'date_from': '2024-03-01', 'date_to': '2025-02-28', 'km_rate': 4.95,
            'line_ids': [(0, 0, dict(zip(('sequence', 'value_to', 'fixed_cost', 'fuel_cents', 'maintenance_cents'), row)))
                         for row in ((1, 230000, 68487, 148.4, 61.4), (2, 345000, 98689, 161.2, 67.8),
                                     (3, 0, 237679, 220.1, 126.9))],
        })

    @classmethod
    def _trip(cls, date='2024-06-10', user=None, **values):
        user = user or cls.driver
        return cls.env['kern.logbook.trip'].with_user(user).create({
            'date': date, 'vehicle_id': cls.vehicle.id, 'user_id': cls.driver.id, 'origin': 'Office',
            'destination': 'Customer', 'reason': 'Meeting', **values})
