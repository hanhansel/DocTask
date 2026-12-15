"""Usernames: the second way to log in, next to the email.

Rules: lowercase letters, digits, dots and underscores, 3-30 characters, unique.
Typed values are lowercased first.  A username never contains "@", so it can
never be mistaken for an email at login.
"""
import re
from typing import Iterable, Optional

from apps.models import db, User

USERNAME_PATTERN = re.compile(r'^[a-z0-9._]{3,30}$')
USERNAME_RULE = 'A username may only contain lowercase letters, digits, dots and underscores (3-30 characters).'


def normalize_username(value) -> str:
    return str(value or '').strip().lower()


def username_problem(username: str, exclude_user_id: Optional[int] = None) -> Optional[str]:
    """Why ``username`` (already normalized) cannot be used, or None."""
    if not username:
        return 'Username is required.'
    if not USERNAME_PATTERN.match(username):
        return USERNAME_RULE
    taken = User.query.filter(User.username == username)
    if exclude_user_id is not None:
        taken = taken.filter(User.id != exclude_user_id)
    if taken.first():
        return 'This username is already used by another account.'
    return None


def username_from_email(email: str, taken: Iterable[str]) -> str:
    """A free username made from the part of the email before "@": budi@x -> budi, then budi2, budi3..."""
    taken = set(taken)
    base = re.sub(r'[^a-z0-9._]', '', (email or '').split('@')[0].lower())[:27]
    if len(base) < 3:
        base = f'user.{base}' if base else 'user'
    candidate, number = base, 2
    while candidate in taken:
        candidate = f'{base}{number}'
        number += 1
    return candidate


def backfill_usernames() -> int:
    """Give every account without a username one made from its email."""
    missing = User.query.filter(User.username.is_(None)).order_by(User.id).all()
    if not missing:
        return 0
    taken = {name for (name,) in db.session.query(User.username).filter(User.username.isnot(None))}
    for user in missing:
        user.username = username_from_email(user.email, taken)
        taken.add(user.username)
    db.session.commit()
    return len(missing)
