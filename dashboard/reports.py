"""Builds the data for a report. Used by the HTML page AND by the CSV/PDF exports,
so the three can never disagree with each other."""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from budgets.models import Budget
from core.utils import add_months, money, month_range, safe_date, week_range
from expenses.models import Expense
from income.models import Income
from savings.models import SavingsContribution, SavingsGoal

from . import services as svc

REPORT_KINDS = [("daily", "Daily summary"), ("weekly", "Weekly summary"), ("monthly", "Monthly summary"),
                ("quarterly", "Quarterly summary"), ("six_month", "Six-month summary"), ("yearly", "Yearly summary"),
                ("income", "Income report"), ("expense", "Expense report"), ("savings", "Savings report"),
                ("budget", "Budget performance")]
SUMMARY_KINDS = {"daily", "weekly", "monthly", "quarterly", "six_month", "yearly"}


def build_report(user, params):
    """params is request.GET. Bad or missing input falls back to safe defaults."""
    today = timezone.localdate()
    kind = params.get("kind", "monthly")
    if kind not in dict(REPORT_KINDS):
        kind = "monthly"
    anchor = min(safe_date(params.get("date")) or today, today)
    if kind == "daily":
        start = end = anchor
    elif kind == "weekly":
        start, end = week_range(anchor)
    elif kind in ("monthly", "budget"):
        start, end = month_range(anchor.year, anchor.month)
    elif kind in ("quarterly", "six_month", "yearly"):
        if kind == "quarterly":
            first_month = ((anchor.month - 1) // 3) * 3 + 1
            last_month = first_month + 2
        elif kind == "six_month":
            first_month = 1 if anchor.month <= 6 else 7
            last_month = first_month + 5
        else:
            first_month, last_month = 1, 12
        start = month_range(anchor.year, first_month)[0]
        end = month_range(anchor.year, last_month)[1]
    else:
        ms, me = month_range(today.year, today.month)
        start = safe_date(params.get("start")) or ms
        end = safe_date(params.get("end")) or me
        if end < start:
            start, end = end, start
    inc, exp, sav = (svc.total_income(user, start, end), svc.total_expenses(user, start, end),
                     svc.total_savings_transfers(user, start, end))
    expenses = Expense.objects.filter(user=user, expense_date__gte=start, expense_date__lte=end).select_related("category")
    unplanned = money(expenses.filter(is_planned=False).aggregate(t=Sum("amount"))["t"])
    show_budget = kind in ("weekly", "monthly", "budget")
    budget = Budget.objects.filter(user=user, month=anchor.month, year=anchor.year).first() if show_budget else None
    per_month = monthly_breakdown(user, start, end) if kind in ("quarterly", "six_month", "yearly") else []
    comparison = None
    if kind in SUMMARY_KINDS:
        previous_start, previous_end = previous_period(kind, start, end)
        previous_income = svc.total_income(user, previous_start, previous_end)
        previous_expenses = svc.total_expenses(user, previous_start, previous_end)
        previous_savings = svc.total_savings_transfers(user, previous_start, previous_end)
        previous_net = money(previous_income - previous_expenses - previous_savings)
        comparison = {
            "start": previous_start, "end": previous_end,
            "income": _change(inc, previous_income), "expenses": _change(exp, previous_expenses),
            "savings": _change(sav, previous_savings), "net": _change(money(inc - exp - sav), previous_net),
        }
    recommendations = []
    if kind in ("weekly", "monthly"):
        from advisor.rules import generate_tips
        recommendations = generate_tips(user, min(end, today))[:4]
    return {
        "kinds": REPORT_KINDS, "kind": kind, "kind_label": dict(REPORT_KINDS)[kind], "anchor": anchor,
        "start": start, "end": end, "income_total": inc, "expense_total": exp, "savings_total": sav,
        "net": money(inc - exp - sav), "unplanned_total": unplanned,
        "by_category": svc.spending_by_category(user, start, end), "by_source": svc.income_by_source(user, start, end),
        "expenses": expenses[:200], "expense_count": expenses.count(),
        "incomes": Income.objects.filter(user=user, date_received__gte=start, date_received__lte=end).select_related("source")[:200],
        "contributions": SavingsContribution.objects.filter(
            goal__user=user, contribution_date__gte=start, contribution_date__lte=end).select_related("goal"),
        "goals": SavingsGoal.objects.filter(user=user),
        "per_day": svc.daily_series(user, start, end) if kind in ("weekly", "monthly") else [],
        "per_month": per_month,
        "budget": budget, "prog": svc.budget_progress(budget) if budget else None,
        "show_budget": show_budget, "comparison": comparison, "recommendations": recommendations,
        "summary": svc.daily_summary(user, start) if kind == "daily" else None,
    }


def previous_period(kind, start, end):
    if kind in ("monthly", "quarterly", "six_month", "yearly"):
        months = {"monthly": 1, "quarterly": 3, "six_month": 6, "yearly": 12}[kind]
        previous_year, previous_month = add_months(start.year, start.month, -months)
        previous_start = month_range(previous_year, previous_month)[0]
        last_year, last_month = add_months(previous_year, previous_month, months - 1)
        previous_end = month_range(last_year, last_month)[1]
        return previous_start, previous_end
    previous_end = start - timedelta(days=1)
    previous_start = previous_end - (end - start)
    return previous_start, previous_end


def _change(current, previous):
    delta = money(current - previous)
    percent = ((delta / abs(previous) * Decimal("100")).quantize(Decimal("0.1"))
               if previous else None)
    return {"current": current, "previous": previous, "delta": delta, "percent": percent}


def monthly_breakdown(user, start, end):
    """Return one income, expense and savings total for each calendar month in a range."""
    def totals(queryset, date_field):
        year_field, month_field = f"{date_field}__year", f"{date_field}__month"
        rows = (queryset.filter(**{f"{date_field}__gte": start, f"{date_field}__lte": end})
                .values(year_field, month_field).annotate(total=Sum("amount")))
        return {(row[year_field], row[month_field]): money(row["total"]) for row in rows}

    income_totals = totals(Income.objects.filter(user=user), "date_received")
    expense_totals = totals(Expense.objects.filter(user=user), "expense_date")
    savings_totals = totals(SavingsContribution.objects.filter(goal__user=user), "contribution_date")
    breakdown, year, month = [], start.year, start.month
    while (year, month) <= (end.year, end.month):
        income = income_totals.get((year, month), Decimal("0.00"))
        expenses = expense_totals.get((year, month), Decimal("0.00"))
        savings = savings_totals.get((year, month), Decimal("0.00"))
        breakdown.append({
            "label": month_range(year, month)[0].strftime("%b %Y"),
            "income": income, "expenses": expenses, "savings": savings,
            "net": money(income - expenses - savings),
        })
        year, month = add_months(year, month, 1)
    return breakdown


def report_sections(ctx):
    """Turn a report into plain tables: [(title, header_row, rows)]. CSV and PDF both render these."""
    kind = ctx["kind"]
    S = []
    S.append(("Summary", ["Item", "Amount"], [
        ["Income received", ctx["income_total"]], ["Expenses", ctx["expense_total"]],
        ["Moved to savings", ctx["savings_total"]], ["Left over in this period", ctx["net"]]]))
    if ctx["per_day"]:
        S.append(("Spending per day", ["Date", "Spent"], [[d["date"].strftime("%a %d %b %Y"), d["total"]] for d in ctx["per_day"]]))
    if ctx["per_month"]:
        S.append(("Monthly breakdown", ["Month", "Income", "Expenses", "Moved to savings", "Left over"],
                  [[m["label"], m["income"], m["expenses"], m["savings"], m["net"]] for m in ctx["per_month"]]))
    if ctx["comparison"]:
        comparison = ctx["comparison"]
        rows = [[label, comparison[key]["current"], comparison[key]["previous"], comparison[key]["delta"],
                 "n/a" if comparison[key]["percent"] is None else f"{comparison[key]['percent']}%"]
                for key, label in (("income", "Income"), ("expenses", "Expenses"), ("savings", "Moved to savings"),
                                   ("net", "Left over"))]
        S.append(("Comparison with previous period", ["Metric", "This period", "Previous period", "Change", "Change %"], rows))
    if ctx["show_budget"] and ctx["prog"]:
        progress = ctx["prog"]
        rows = [[row["name"], row["allocated"], row["actual"], row["remaining"],
                 "no limit" if row["pct"] is None else f"{row['pct']}%",
                 {"over": "Over budget", "warning": "Near limit", "ok": "On track"}[row["status"]]]
                for row in progress["rows"]]
        S.append((f"Monthly budget performance: {ctx['budget'].label}",
                  ["Category", "Limit", "Actual", "Remaining", "Used", "Status"], rows))
    if ctx["recommendations"]:
        S.append(("Personalized recommendations", ["Suggestion", "Why it may help"],
                  [[tip["title"], tip["text"]] for tip in ctx["recommendations"]]))
    if kind not in ("savings", "budget"):
        if kind != "income":
            S.append(("Expenses by category", ["Category", "Transactions", "Total"],
                      [[c["name"], c["count"], c["total"]] for c in ctx["by_category"]]))
        if kind != "expense":
            S.append(("Income by source", ["Source", "Transactions", "Total"],
                      [[s["name"], s["count"], s["total"]] for s in ctx["by_source"]]))
    if kind == "income":
        S.append(("Income records", ["Date", "Source", "Description", "Amount"],
                  [[i.date_received.strftime("%d %b %Y"), i.source.name, i.description, i.amount] for i in ctx["incomes"]]))
    if kind in ("expense", "daily"):
        S.append(("Expense records", ["Date", "Description", "Category", "Paid with", "Planned?", "Amount"],
                  [[e.expense_date.strftime("%d %b %Y"), e.description, e.category.name, e.get_payment_method_display(),
                    "Planned" if e.is_planned else "Unplanned", e.amount] for e in ctx["expenses"]]))
    if kind == "savings":
        S.append(("Goal progress", ["Goal", "Saved", "Target", "Remaining", "Progress"],
                  [[g.name, g.current_amount, g.target_amount, g.remaining, f"{g.progress}%"] for g in ctx["goals"]]))
        S.append(("Contributions in this period", ["Date", "Goal", "Amount"],
                  [[c.contribution_date.strftime("%d %b %Y"), c.goal.name, c.amount] for c in ctx["contributions"]]))
    return S


def period_text(ctx):
    s, e = ctx["start"], ctx["end"]
    return s.strftime("%d %B %Y") if s == e else f"{s:%d %B %Y} to {e:%d %B %Y}"
