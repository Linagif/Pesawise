from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render

from core.templatetags.money import kes

from .forms import BalanceAdjustmentForm, MoneyAccountForm, MoneyTransferForm
from .models import BalanceAdjustment, MoneyAccount
from .services import accounts_with_balances, create_transfer


@login_required
def account_list(request):
    accounts = accounts_with_balances(request.user)
    total_balance = sum((account.balance for account in accounts), Decimal("0.00"))
    return render(request, "wallets/list.html", {"accounts": accounts, "total_balance": total_balance})


@login_required
def account_add(request):
    form = MoneyAccountForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        account = form.save(commit=False)
        account.user = request.user
        account.save()
        messages.success(request, f"{account.name} added.")
        return redirect("wallets:list")
    return render(request, "form_page.html", {
        "title": "Add money account", "form": form, "submit_label": "Add account",
        "cancel_url": "wallets:list",
    })


@login_required
def transfer_add(request):
    initial = {}
    if request.method == "GET" and request.GET.get("source"):
        initial["source_account"] = request.GET["source"]
    form = MoneyTransferForm(request.POST or None, user=request.user, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            transfer = create_transfer(
                request.user,
                form.cleaned_data["source_account"].pk,
                form.cleaned_data["destination_account"].pk,
                form.cleaned_data["amount"],
                form.cleaned_data["transfer_date"],
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(
                request,
                f"Moved {kes(transfer.amount)} from {transfer.source_account.name} "
                f"to {transfer.destination_account.name}.",
            )
            return redirect("wallets:list")
    return render(request, "form_page.html", {
        "title": "Transfer between accounts", "form": form, "submit_label": "Transfer money",
        "cancel_url": "wallets:list",
        "note": "The amount will be subtracted from the source account and added to the destination account.",
    })


@login_required
def account_edit(request, pk):
    account = get_object_or_404(MoneyAccount, pk=pk, user=request.user)
    form = MoneyAccountForm(request.POST or None, user=request.user, instance=account)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Account updated.")
        return redirect("wallets:list")
    return render(request, "form_page.html", {
        "title": f"Edit {account.name}", "form": form, "submit_label": "Save changes",
        "cancel_url": "wallets:list",
    })


@login_required
def account_delete(request, pk):
    account = get_object_or_404(MoneyAccount, pk=pk, user=request.user)
    if request.method == "POST":
        name = account.name
        account.delete()
        messages.success(request, f"{name} deleted. Linked income and expenses are kept without an account.")
        return redirect("wallets:list")
    return render(request, "confirm_delete.html", {
        "object_label": f"the {account.name} account",
        "cancel_url": "wallets:list",
        "warning": "Its balance adjustments and transfers will be deleted. Linked income and expenses will remain in your records.",
    })


@login_required
def adjustment_add(request, pk):
    account = get_object_or_404(MoneyAccount, pk=pk, user=request.user)
    form = BalanceAdjustmentForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        adjustment = form.save(commit=False)
        adjustment.account = account
        adjustment.save()
        messages.success(request, f"Balance adjusted by {kes(adjustment.amount)}.")
        return redirect("wallets:list")
    return render(request, "form_page.html", {
        "title": f"Adjust {account.name}", "form": form, "submit_label": "Save adjustment",
        "cancel_url": "wallets:list",
    })


@login_required
def adjustment_edit(request, pk):
    adjustment = get_object_or_404(BalanceAdjustment, pk=pk, account__user=request.user)
    form = BalanceAdjustmentForm(request.POST or None, user=request.user, instance=adjustment)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Balance adjustment updated.")
        return redirect("wallets:list")
    return render(request, "form_page.html", {
        "title": f"Edit adjustment for {adjustment.account.name}", "form": form,
        "submit_label": "Save changes", "cancel_url": "wallets:list",
    })


@login_required
def adjustment_delete(request, pk):
    adjustment = get_object_or_404(BalanceAdjustment, pk=pk, account__user=request.user)
    if request.method == "POST":
        adjustment.delete()
        messages.success(request, "Balance adjustment deleted.")
        return redirect("wallets:list")
    return render(request, "confirm_delete.html", {
        "object_label": f"the {kes(adjustment.amount)} adjustment ({adjustment.description})",
        "cancel_url": "wallets:list",
    })
