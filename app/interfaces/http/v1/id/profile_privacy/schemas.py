"""Bodies of the profile privacy routes."""

import datetime as dt

from app.shared.contracts.profile_privacy import INTERESTS_MAX, ProfilePrivacy

from pydantic import BaseModel, Field


class ProfilePrivacyBody(BaseModel):
    """What the student chooses to show and whether others may find them."""

    show_photo: bool
    show_certificates: bool
    show_courses: bool
    show_badges: bool
    discoverable: bool
    interests: str = Field(max_length=INTERESTS_MAX)


class ProfilePrivacyResponse(ProfilePrivacyBody):
    """The stored choices; `confirmed_at` null means the dialog is still due."""

    confirmed_at: dt.datetime | None

    @classmethod
    def of(cls, privacy: ProfilePrivacy) -> "ProfilePrivacyResponse":
        """Map the contract dataclass."""
        return cls(
            show_photo=privacy.show_photo,
            show_certificates=privacy.show_certificates,
            show_courses=privacy.show_courses,
            show_badges=privacy.show_badges,
            discoverable=privacy.discoverable,
            interests=privacy.interests,
            confirmed_at=privacy.confirmed_at,
        )


class InterestsDraftResponse(BaseModel):
    """Interests drafted from the student's admission application."""

    interests: str
