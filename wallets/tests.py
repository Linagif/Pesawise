from decimal import Decimal as D

from django.urls import reverse

from core.testing import BaseTestCase, cat
from expenses.models import Expense
from income.models import Income

from .models import BalanceAdjustment, MoneyAccount, MoneyTransfer
from .services import accounts_with_balances


class MoneyAccountTests(BaseTestCase):
    def account(self, user=None, **values):
        defaults = {"name": "Everyday", "account_type": MoneyAccount.MOBILE_MONEY, "opening_balance": D("1000.00")}
        defaults.update(values)
        return MoneyAccount.objects.create(user=user or self.user, **defaults)

    def test_account_list_shows_private_balance_and_adjustments(self):
        account = self.account()
        other_account = self.account(user=self.other, name="Other wallet")
        BalanceAdjustment.objects.create(account=account, amount=D("25.00"), description="Cash found")
        BalanceAdjustment.objects.create(account=other_account, amount=D("900.00"), description="Private")

        response = self.client.get(reverse("wallets:list"))

        self.assertEqual(len(response.context["accounts"]), 1)
        self.assertEqual(response.context["accounts"][0].balance, D("1025.00"))
        self.assertContains(response, "Everyday")
        self.assertNotContains(response, "Other wallet")

    def test_balance_adds_linked_income_adjustments_and_subtracts_expenses(self):
        account = self.account()
        income = self.income(500)
        income.account = account
        income.save()
        expense = self.expense(200)
        expense.account = account
        expense.save()
        self.income(900)  # unassigned income does not affect the account
        BalanceAdjustment.objects.create(account=account, amount=D("-50.00"), description="Correction")

        balance = accounts_with_balances(self.user)[0].balance

        self.assertEqual(balance, D("1250.00"))

    def test_create_account_and_reject_duplicate_name(self):
        self.account()
        response = self.client.post(reverse("wallets:add"), {
            "name": " everyday ", "account_type": MoneyAccount.CASH, "opening_balance": "20.00",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(MoneyAccount.objects.filter(user=self.user).count(), 1)

    def test_account_is_required_for_new_income_and_expense(self):
        account = self.account()
        income_data = {
            "source": cat("Parents or guardians", "INCOME").pk, "amount": "500", "date_received": self.today.isoformat(),
            "description": "Allowance", "notes": "",
        }
        expense_data = {
            "amount": "100", "description": "Lunch", "category": cat("Food").pk,
            "expense_date": self.today.isoformat(), "payment_method": "MPESA", "is_planned": "True", "notes": "",
        }

        self.assertEqual(self.client.post(reverse("income:add"), income_data).status_code, 200)
        self.assertEqual(self.client.post(reverse("expenses:add"), expense_data).status_code, 200)
        self.assertEqual((Income.objects.count(), Expense.objects.count()), (0, 0))

        income_data["account"] = account.pk
        expense_data["account"] = account.pk
        self.client.post(reverse("income:add"), income_data)
        self.client.post(reverse("expenses:add"), expense_data)
        self.assertEqual((Income.objects.get().account, Expense.objects.get().account), (account, account))

    def test_cannot_link_transaction_to_another_users_account(self):
        theirs = self.account(user=self.other, name="Bob's account")
        response = self.client.post(reverse("expenses:add"), {
            "amount": "100", "description": "Lunch", "category": cat("Food").pk,
            "expense_date": self.today.isoformat(), "account": theirs.pk,
            "payment_method": "MPESA", "is_planned": "True", "notes": "",
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Expense.objects.filter(user=self.user).exists())

    def test_adjustment_add_and_delete_recalculate_balance(self):
        account = self.account()
        response = self.client.post(reverse("wallets:adjust", args=[account.pk]), {
            "amount": "-75.50", "description": "Bank fee correction", "adjustment_date": self.today.isoformat(),
        })
        self.assertRedirects(response, reverse("wallets:list"))
        adjustment = BalanceAdjustment.objects.get(account=account)
        self.assertEqual(accounts_with_balances(self.user)[0].balance, D("924.50"))

        self.client.post(reverse("wallets:adjustment_delete", args=[adjustment.pk]))
        self.assertEqual(accounts_with_balances(self.user)[0].balance, D("1000.00"))

    def test_transfer_moves_balance_between_accounts_and_appears_in_history(self):
        source = self.account(name="Cash", opening_balance=D("1000.00"))
        destination = self.account(name="Bank", opening_balance=D("100.00"))

        response = self.client.post(reverse("wallets:transfer"), {
            "source_account": source.pk,
            "destination_account": destination.pk,
            "amount": "250.00",
            "transfer_date": self.today.isoformat(),
        })

        self.assertRedirects(response, reverse("wallets:list"))
        self.assertEqual(MoneyTransfer.objects.count(), 1)
        balances = {account.pk: account.balance for account in accounts_with_balances(self.user)}
        self.assertEqual(balances[source.pk], D("750.00"))
        self.assertEqual(balances[destination.pk], D("350.00"))
        self.assertEqual(sum(balances.values()), D("1100.00"))
        self.assertContains(self.client.get(reverse("wallets:list")), "Transfer history (1)")

    def test_transfer_cannot_overdraw_or_use_another_users_account(self):
        source = self.account(opening_balance=D("100.00"))
        destination = self.account(name="Bank")
        theirs = self.account(user=self.other, name="Private")

        response = self.client.post(reverse("wallets:transfer"), {
            "source_account": source.pk,
            "destination_account": destination.pk,
            "amount": "100.01",
            "transfer_date": self.today.isoformat(),
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(MoneyTransfer.objects.exists())

        response = self.client.post(reverse("wallets:transfer"), {
            "source_account": source.pk,
            "destination_account": theirs.pk,
            "amount": "10.00",
            "transfer_date": self.today.isoformat(),
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(MoneyTransfer.objects.exists())

    def test_transfer_cannot_target_the_source_account(self):
        account = self.account()

        response = self.client.post(reverse("wallets:transfer"), {
            "source_account": account.pk,
            "destination_account": account.pk,
            "amount": "10.00",
            "transfer_date": self.today.isoformat(),
        })

        self.assertEqual(response.status_code, 200)
        self.assertFalse(MoneyTransfer.objects.exists())

    def test_zero_adjustment_is_rejected(self):
        account = self.account()
        response = self.client.post(reverse("wallets:adjust", args=[account.pk]), {
            "amount": "0", "description": "No change", "adjustment_date": self.today.isoformat(),
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(BalanceAdjustment.objects.exists())

    def test_other_users_accounts_are_not_editable(self):
        account = self.account(user=self.other, name="Other")
        self.assertEqual(self.client.get(reverse("wallets:edit", args=[account.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("wallets:delete", args=[account.pk])).status_code, 404)

    def test_deleting_account_keeps_linked_transactions(self):
        account = self.account()
        expense = self.expense(80)
        expense.account = account
        expense.save()

        self.client.post(reverse("wallets:delete", args=[account.pk]))

        expense.refresh_from_db()
        self.assertIsNone(expense.account)
        self.assertTrue(Expense.objects.filter(pk=expense.pk).exists())
