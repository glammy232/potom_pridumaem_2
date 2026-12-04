from typing import Literal
from pydantic import Field, SecretStr, StrictInt, field_validator
from .contracts import Model, Template, Timestamp, Money, PositiveMoney, Role

class Credentials(Model):
    login: str
    password: SecretStr

    @field_validator('login')
    @classmethod
    def login_format(cls, value):
        import re
        value = value.strip().lower()
        if not re.fullmatch(r'[a-z][a-z0-9_]{2,31}', value):
            raise ValueError('login: 3–32 latin letters/digits/underscore, starts with a letter')
        return value

    @field_validator('password')
    @classmethod
    def password_length(cls, value):
        if not 8 <= len(value.get_secret_value()) <= 128:
            raise ValueError('password: 8–128 characters')
        return value

class CreateDeal(Model):
    title: str = Field(default='', max_length=120)

    @field_validator('title')
    @classmethod
    def clean_title(cls, value):
        return value.strip()

    creator_role: Role = 'payee'
    template: Template
    description: str = Field(min_length=1, max_length=8000)
    timezone: str = 'UTC'

class MessageRequest(Model):
    message_id: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=8000)
    expected_version: int = Field(ge=1)

class PrepareRequest(Model):
    property_address: str | None = Field(default=None, min_length=5, max_length=500)
    confirmed_amounts: dict[str, StrictInt] | None = None
    accept_escrow: bool = False
    recipient_login: str
    expected_version: int = Field(ge=1)
    initial_time: Timestamp
    mode: Literal['baseline', 'multi_agent'] = 'multi_agent'

class SignatureRequest(Model):
    expected_version: int = Field(ge=1)
    dsl_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')

class ReviseRequest(Model):
    expected_version: int = Field(ge=1)
    description: str = Field(min_length=1, max_length=8000)

class StartRequest(SignatureRequest):
    pass

class EventRequest(Model):
    event_id: str = Field(min_length=1, max_length=128)
    expected_revision: StrictInt = Field(ge=0)
    type: Literal['delivery_confirmed', 'service_accepted', 'apartment_handover_confirmed', 'advance_time', 'advance_reserved', 'advance_withdrawn', 'dispute_opened', 'dispute_resolution_proposed', 'dispute_resolution_approved', 'cancel_requested', 'cancel_approved']
    virtual_time: Timestamp
    payload: dict = Field(default_factory=dict)

class TopUpRequest(Model):
    amount_minor: PositiveMoney

class ChangePasswordRequest(Model):
    current_password: SecretStr
    new_password: SecretStr

    @field_validator('new_password')
    @classmethod
    def new_password_length(cls, value):
        if not 8 <= len(value.get_secret_value()) <= 128:
            raise ValueError('password: 8–128 characters')
        return value


class DeleteDealRequest(Model):
    expected_version: int = Field(ge=1)

class ProfileNameRequest(Model):
    full_name: str = Field(min_length=3, max_length=160)

    @field_validator('full_name')
    @classmethod
    def normalize_name(cls, value):
        value=' '.join(value.split())
        if len(value.split())<2 or any(not (c.isalpha() or c in " -’'") for c in value):
            raise ValueError('Укажите фамилию и имя буквами; отчество необязательно')
        return value

class RegistrationCredentials(Credentials):
    full_name: str | None = None

    @field_validator('full_name')
    @classmethod
    def name_format(cls,value):
        return ProfileNameRequest(full_name=value).full_name if value is not None else None
