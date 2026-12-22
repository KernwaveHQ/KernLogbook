from odoo.addons.kern_logbook.tests.common import KernLogbookCommon
from odoo.exceptions import UserError
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestKernLogbookExpense(KernLogbookCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.product = cls.env['product.product'].create({
            'name': 'Kilometres', 'type': 'service', 'can_be_expensed': True, 'standard_price': 4.95,
            'uom_id': cls.env.ref('uom.product_uom_km').id})
        cls.env.company.kern_logbook_expense_product_id = cls.product
        cls.employee = cls.env['hr.employee'].create({'name': 'Driver', 'user_id': cls.driver.id})

    def test_claim(self):
        trips = self._trip('2024-06-10', distance=60) | self._trip('2024-06-11', distance=40)
        trips |= self._trip('2024-06-12', distance=500, trip_type='private')
        moves = self.env['account.move'].search_count([])
        action = trips.action_create_expense()
        expense = self.env['hr.expense'].browse(action['res_id'])
        self.assertEqual((expense.employee_id, expense.quantity, expense.state), (self.employee, 100, 'draft'))
        self.assertAlmostEqual(expense.total_amount, 495)
        self.assertEqual(trips.mapped(lambda trip: bool(trip.expense_id)), [True, True, False])
        self.assertEqual(self.env['account.move'].search_count([]), moves)  # nothing in the books yet
        with self.assertRaises(UserError):
            trips.action_create_expense()  # never twice
        with self.assertRaises(UserError):
            trips[0].distance = 70
        with self.assertRaises(UserError):
            trips[0].unlink()
        trips[0].note = 'Still fine'
        expense.unlink()
        trips.invalidate_recordset()
        self.assertFalse(trips.expense_id)
        trips[0].distance = 70

    def test_claim_from_closed_logbook(self):
        trip = self._trip(distance=60)
        trip.logbook_id.write({'odometer_open': 100, 'odometer_close': 300})
        trip.logbook_id.action_close()
        trip.action_create_expense()
        self.assertTrue(trip.expense_id)

    def test_refusals(self):
        with self.assertRaises(UserError):
            self._trip(distance=0).action_create_expense()
        trip = self._trip(distance=10)
        self.product.standard_price = 0
        with self.assertRaises(UserError):
            trip.action_create_expense()
        self.product.standard_price = 4
        self.employee.user_id = False
        with self.assertRaises(UserError):
            trip.action_create_expense()
