from decimal import Decimal

from django import forms
from django.utils import timezone

from core.forms import DATE_WIDGET, UserModelForm, style_fields
from core.validators import not_in_future

from .models import BalanceAdjustment, MoneyAccount
from .services import accounts_with_balances


class MoneyAccountForm(UserModelForm):
    class Meta:
        model = MoneyAccount
        fields = ["name", "account_type", "opening_balance"]
        labels = {"opening_balance": "Starting balance (KSh)"}
        help_texts = {
            "opening_balance": "The balance before any income or expenses linked to this account.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["opening_balance"].widget.attrs.update({"step": "0.01", "min": "0", "inputmode": "decimal"})
        if self.user and not self.instance.pk:
            self.instance.user = self.user

    def clean_name(self):
        return self.cleaned_data["name"].strip()


class BalanceAdjustmentForm(UserModelForm):
    class Meta:
        model = BalanceAdjustment
        fields = ["amount", "description", "adjustment_date"]
        labels = {"amount": "Adjustment (KSh)", "adjustment_date": "Date"}
        widgets = {
            "amount": forms.NumberInput(attrs={"step": "0.01", "inputmode": "decimal"}),
            "adjustment_date": DATE_WIDGET(),
        }
        help_texts = {
            "amount": "Use a positive amount to add to the balance, or a negative amount to subtract.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["adjustment_date"].widget.attrs["max"] = timezone.localdate().isoformat()
        if not self.instance.pk:
            self.fields["adjustment_date"].initial = timezone.localdate()

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if amount == Decimal("0"):
            raise forms.ValidationError("Adjustment cannot be zero.")
        return amount


class MoneyTransferForm(forms.Form):
    source_account = forms.ModelChoiceField(queryset=MoneyAccount.objects.none(), label="From account")
    destination_account = forms.ModelChoiceField(queryset=MoneyAccount.objects.none(), label="To account")
    amount = forms.DecimalField(
        label="Amount (KSh)", min_value=Decimal("0.01"), max_digits=12, decimal_places=2,
        widget=forms.NumberInput(attrs={"step": "0.01", "min": "0.01", "inputmode": "decimal"}),
    )
    transfer_date = forms.DateField(
        label="Date", initial=timezone.localdate, validators=[not_in_future], widget=DATE_WIDGET(),
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        accounts = MoneyAccount.objects.filter(user=user)
        self.fields["source_account"].queryset = accounts
        self.fields["destination_account"].queryset = accounts
        self.fields["transfer_date"].widget.attrs["max"] = timezone.localdate().isoformat()
        style_fields(self)

    def clean(self):
        cleaned_data = super().clean()
        source = cleaned_data.get("source_account")
        destination = cleaned_data.get("destination_account")
        amount = cleaned_data.get("amount")

        if source and destination and source.pk == destination.pk:
            self.add_error("destination_account", "Choose a different destination account.")
        if source and amount:
            balances = {account.pk: account.balance for account in accounts_with_balances(self.user)}
            if amount > balances.get(source.pk, Decimal("0.00")):
                self.add_error("amount", "The transfer amount cannot exceed the source account balance.")
        return cleaned_data
