from enum import Enum


class ProfileStatus(str, Enum):
    draft = "draft"
    active = "active"
    paused = "paused"


class AccountKind(str, Enum):
    """Роль в сервисе: помощник (волонтёр) или нуждающийся."""

    helper = "helper"
    beneficiary = "beneficiary"


class HelpRequestStatus(str, Enum):
    open = "open"
    taken = "taken"
    fulfilled = "fulfilled"
    cancelled = "cancelled"


class Role(str, Enum):
    volunteer = "volunteer"
    coordinator = "coordinator"
    admin = "admin"


class EventStatus(str, Enum):
    draft = "draft"
    published = "published"
    running = "running"
    completed = "completed"
    cancelled = "cancelled"


class RegistrationStatus(str, Enum):
    confirmed = "confirmed"
    waitlist = "waitlist"
    cancelled = "cancelled"
    completed = "completed"


class NotificationStatus(str, Enum):
    pending = "pending"
    sent = "sent"
    failed = "failed"
    skipped = "skipped"


class NotificationKind(str, Enum):
    reminder = "reminder"
    event_changed = "event_changed"
    waitlist_offer = "waitlist_offer"
    broadcast = "broadcast"
    help_review_request = "help_review_request"
    shift_survey = "shift_survey"
    level_up = "level_up"
