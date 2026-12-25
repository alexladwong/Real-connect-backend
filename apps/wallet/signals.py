"""Coin rewards.

Coins are granted when a member finishes their profile — not at signup.
The grant is idempotent via ``profile_reward:{user_id}`` so repeated profile
saves never double-credit.
"""
import logging

from django.db.models.signals import post_save
from django.dispatch import receiver

logger = logging.getLogger(__name__)


@receiver(post_save, sender="profiles.Profile")
def grant_profile_reward(sender, instance, **kwargs):
    try:
        from apps.wallet.models import WalletConfig
        from apps.wallet.services import award_profile_reward

        cfg = WalletConfig.get()
        if instance.completion_percent >= cfg.profile_reward_min_completion:
            award_profile_reward(instance.user, amount=cfg.welcome_points)
    except Exception:
        # Never block profile saves on wallet issues; the grant is idempotent.
        logger.exception("Profile reward grant failed for user %s", instance.user_id)
