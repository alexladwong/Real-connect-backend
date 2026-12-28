"""Django admin wallet corrections are ledger-backed and permission protected."""
import uuid

import pytest
from django.test import Client
from django.urls import reverse

from apps.accounts.models import AccountStatus, User
from apps.wallet.models import Wallet, WalletTransaction
from apps.wallet.services import credit, get_or_create_wallet

pytestmark = pytest.mark.django_db

PASSWORD = "Str0ng!Passw0rd"


def make_member(email="wallet-member@example.com"):
    return User.objects.create_user(
        email=email,
        password=PASSWORD,
        status=AccountStatus.ACTIVE,
        date_of_birth="1995-01-01",
    )


def make_admin():
    return User.objects.create_superuser(
        email="wallet-admin@example.com",
        password=PASSWORD,
        date_of_birth="1990-01-01",
    )


def test_admin_adjustment_credits_and_debits_through_ledger():
    member = make_member()
    wallet = get_or_create_wallet(member)
    admin_user = make_admin()
    client = Client()
    client.force_login(admin_user)
    url = reverse("admin:wallet_wallet_adjust", args=[wallet.pk])

    response = client.get(url)
    assert response.status_code == 200
    key = response.context["form"]["idempotency_key"].value()

    response = client.post(url, {
        "idempotency_key": key,
        "amount": "125",
        "reason": "Verified mobile-money settlement was not credited.",
    })
    assert response.status_code == 302
    wallet.refresh_from_db()
    assert wallet.balance == 125
    credit_tx = WalletTransaction.objects.get(wallet=wallet)
    assert credit_tx.amount == 125
    assert credit_tx.actor == admin_user
    assert credit_tx.tx_type == "admin_adjustment"
    assert credit_tx.balance_after == 125
    assert credit_tx.metadata_safe["reason"] == "Verified mobile-money settlement was not credited."

    # A repeated POST with the same idempotency key is safe after a lost response.
    response = client.post(url, {
        "idempotency_key": key,
        "amount": "125",
        "reason": "Verified mobile-money settlement was not credited.",
    })
    assert response.status_code == 302
    wallet.refresh_from_db()
    assert wallet.balance == 125
    assert WalletTransaction.objects.filter(wallet=wallet, idempotency_key=key).count() == 1

    # A different key can make a deliberate debit; the ledger records a signed delta.
    debit_key = uuid.uuid4().hex
    response = client.post(url, {
        "idempotency_key": debit_key,
        "amount": "-25",
        "reason": "Remove duplicate coins from the original settlement.",
    })
    assert response.status_code == 302
    wallet.refresh_from_db()
    assert wallet.balance == 100
    debit_tx = WalletTransaction.objects.get(idempotency_key=debit_key)
    assert debit_tx.amount == -25
    assert debit_tx.balance_after == 100
    assert debit_tx.actor == admin_user


def test_admin_cannot_debit_wallet_below_zero():
    member = make_member()
    wallet = get_or_create_wallet(member)
    credit(user=member, amount=5, tx_type="promotional",
           idempotency_key="wallet-admin-test-seed", description="test seed")
    client = Client()
    client.force_login(make_admin())
    url = reverse("admin:wallet_wallet_adjust", args=[wallet.pk])

    response = client.get(url)
    key = response.context["form"]["idempotency_key"].value()
    response = client.post(url, {
        "idempotency_key": key,
        "amount": "-6",
        "reason": "Attempted correction greater than balance.",
    })
    assert response.status_code == 200
    assert b"Cannot debit below zero" in response.content
    wallet.refresh_from_db()
    assert wallet.balance == 5
    assert not WalletTransaction.objects.filter(
        wallet=wallet, tx_type="admin_adjustment"
    ).exists()


def test_wallet_balance_is_read_only_in_admin_change_form():
    member = make_member()
    wallet = get_or_create_wallet(member)
    client = Client()
    client.force_login(make_admin())

    response = client.get(reverse("admin:wallet_wallet_change", args=[wallet.pk]))
    assert response.status_code == 200
    assert b'name="balance"' not in response.content
    assert b"Adjust wallet balance" in response.content


def test_admin_adjustment_requires_reason_and_stable_key():
    member = make_member()
    wallet = get_or_create_wallet(member)
    client = Client()
    client.force_login(make_admin())
    url = reverse("admin:wallet_wallet_adjust", args=[wallet.pk])

    response = client.post(url, {"amount": "10", "reason": ""})
    assert response.status_code == 200
    assert WalletTransaction.objects.filter(
        wallet=wallet, tx_type="admin_adjustment"
    ).count() == 0
