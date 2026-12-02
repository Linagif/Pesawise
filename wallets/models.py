from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from core.validators import not_in_future, positive_amount


class MoneyAccount(models.Model):
    CASH = "CASH"
    BANK = "BANK"
    MOBILE_MONEY = "MOBILE_MONEY"
    SAVINGS = "SAVINGS"
    OTHER = "OTHER"
    TYPE_CHOICES = [
        (CASH, "Cash"),
        (BANK, "Bank account"),
        (MOBILE_MONEY, "Mobile money"),
        (SAVINGS, "Savings account"),
        (OTHER, "Other"),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="money_accounts")
    name = models.CharField(max_length=80)
    account_type = models.CharField(max_length=12, choices=TYPE_CHOICES)
    opening_balance = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"),
                                          validators=[MinValueValidator(Decimal("0.00"))])
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(fields=["user", "name"], name="wallet_unique_name_per_user"),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        if self.name and self.user_id:
            self.name = self.name.strip()
            clash = MoneyAccount.objects.filter(user=self.user, name__iexact=self.name).exclude(pk=self.pk)
            if clash.exists():
                raise ValidationError({"name": "You already have an account with this name."})


class BalanceAdjustment(models.Model):
    account = models.ForeignKey(MoneyAccount, on_delete=models.CASCADE, related_name="balance_adjustments")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    description = models.CharField(max_length=200)
    adjustment_date = models.DateField(default=timezone.localdate, validators=[not_in_future])
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-adjustment_date", "-id"]
        constraints = [
            models.CheckConstraint(condition=~models.Q(amount=0), name="wallet_adjustment_nonzero"),
        ]

    def __str__(self):
        return f"{self.description} ({self.amount})"

    def clean(self):
        if self.amount == 0:
            raise ValidationError({"amount": "Adjustment cannot be zero."})


class MoneyTransfer(models.Model):
    source_account = models.ForeignKey(MoneyAccount, on_delete=models.CASCADE, related_name="outgoing_transfers")
    destination_account = models.ForeignKey(MoneyAccount, on_delete=models.CASCADE, related_name="incoming_transfers")
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[positive_amount])
    transfer_date = models.DateField(default=timezone.localdate, validators=[not_in_future])
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-transfer_date", "-id"]
        constraints = [
            models.CheckConstraint(condition=~models.Q(source_account=models.F("destination_account")),
                                   name="wallet_transfer_different_accounts"),
        ]

    def __str__(self):
        return f"{self.amount} from {self.source_account} to {self.destination_account}"
