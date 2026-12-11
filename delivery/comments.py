import random

from django.db.models import F
from django.utils import timezone


def pick_for(video_key=""):
    """Sabse kam use huye 40 mein se random — tarteeb tatti nahi hoti."""
    from .models import CommentTemplate

    rows = list(CommentTemplate.objects.filter(active=True).order_by("used_count", "last_used_at")[:40])
    if not rows:
        return ""
    chosen = random.choice(rows)
    CommentTemplate.objects.filter(pk=chosen.pk).update(
        used_count=F("used_count") + 1, last_used_at=timezone.now()
    )
    return chosen.text
