from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum

from expenses.models import Expense
from income.models import Income

from .models import BalanceAdjustment, MoneyAccount, MoneyTransfer


def accounts_with_balances(user):
    accounts = list(MoneyAccount.objects.filter(user=user).prefetch_related("balance_adjustments"))
    if not accounts:
        return accounts
    account_ids = [account.pk for account in accounts]

    def totals(model):
        return dict(model.objects.filter(account_id__in=account_ids)
                    .values("account_id").annotate(total=Sum("amount"))
                    .values_list("account_id", "total"))

    income_totals = totals(Income)
    expense_totals = totals(Expense)
    adjustment_totals = totals(BalanceAdjustment)
    outgoing_totals = dict(MoneyTransfer.objects.filter(source_account_id__in=account_ids)
                           .values("source_account_id").annotate(total=Sum("amount"))
                           .values_list("source_account_id", "total"))
    incoming_totals = dict(MoneyTransfer.objects.filter(destination_account_id__in=account_ids)
                           .values("destination_account_id").annotate(total=Sum("amount"))
                           .values_list("destination_account_id", "total"))
    for account in accounts:
        account.balance = (
            account.opening_balance
            + income_totals.get(account.pk, Decimal("0.00"))
            - expense_totals.get(account.pk, Decimal("0.00"))
            + adjustment_totals.get(account.pk, Decimal("0.00"))
            - outgoing_totals.get(account.pk, Decimal("0.00"))
            + incoming_totals.get(account.pk, Decimal("0.00"))
        )
        account.transfer_history = []

    account_by_id = {account.pk: account for account in accounts}
    for transfer in MoneyTransfer.objects.filter(
        source_account_id__in=account_ids
    ).select_related("source_account", "destination_account"):
        account_by_id[transfer.source_account_id].transfer_history.append({
            "date": transfer.transfer_date,
            "amount": -transfer.amount,
            "other_account": transfer.destination_account.name,
            "id": transfer.pk,
        })
    for transfer in MoneyTransfer.objects.filter(
        destination_account_id__in=account_ids
    ).select_related("source_account", "destination_account"):
        account_by_id[transfer.destination_account_id].transfer_history.append({
            "date": transfer.transfer_date,
            "amount": transfer.amount,
            "other_account": transfer.source_account.name,
            "id": transfer.pk,
        })
    for account in accounts:
        account.transfer_history.sort(key=lambda row: (row["date"], row["id"]), reverse=True)
    return accounts


@transaction.atomic
def create_transfer(user, source_id, destination_id, amount, transfer_date):
    accounts = list(MoneyAccount.objects.select_for_update().filter(
        user=user, pk__in=[source_id, destination_id]
    ).order_by("pk"))
    if len(accounts) != 2 or source_id == destination_id:
        raise ValidationError("Choose two different money accounts that belong to you.")

    balances = {account.pk: account.balance for account in accounts_with_balances(user)}
    if amount > balances.get(source_id, Decimal("0.00")):
        raise ValidationError("The transfer amount cannot exceed the source account balance.")

    account_by_id = {account.pk: account for account in accounts}
    return MoneyTransfer.objects.create(
        source_account=account_by_id[source_id],
        destination_account=account_by_id[destination_id],
        amount=amount,
        transfer_date=transfer_date,
    )
