"""Server-owned dialogue context for the GigaChat interviewer."""

import re
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from typing import Literal, Mapping

Role = Literal["payer", "payee"]
Template = Literal["rental", "sale", "service"]

ROLE_NAMES = {
    "rental": {"payer": "арендатор", "payee": "арендодатель"},
    "sale": {"payer": "покупатель", "payee": "продавец"},
    "service": {"payer": "заказчик", "payee": "исполнитель"},
}
DEADLINES = {
    "rental": ("handover_deadline_at", "подтвердить получение ключей"),
    "sale": ("confirmation_deadline_at", "подтвердить получение товара"),
    "service": ("acceptance_deadline_at", "принять работу"),
}
SAME_DAY = re.compile(r"(?:(?:сразу\s+)?в\s+)?(?:тот\s+же\s+)?день\s+начала\s+аренды[.!]?")
CLOCK = re.compile(r"(?:(?:до|к)\s+)?([01]?\d|2[0-3]):([0-5]\d)[.!]?")
NUMBER = re.compile(r"([0-9]{1,2})(?:\s*[-–]?\s*(?:го|е))?[.!]?")


@dataclass(frozen=True)
class ActiveQuestion:
    field: str
    # Number → stable server preset. None reserves a menu entry for free text.
    choices: Mapping[int, str | None] | None = None
    local_date: date | None = None


def load_question(value: dict | None) -> ActiveQuestion | None:
    if not value:
        return None
    choices=value.get('choices')
    return ActiveQuestion(value['field'],
                          choices={int(k):v for k,v in choices.items()} if choices else None,
                          local_date=date.fromisoformat(value['local_date']) if value.get('local_date') else None)


def dump_question(value: ActiveQuestion | None) -> dict | None:
    if value is None:return None
    result=asdict(value)
    if value.local_date:result['local_date']=value.local_date.isoformat()
    return result


@dataclass(frozen=True)
class Resolution:
    terms: dict[str, int | str] | None = None
    next_question: ActiveQuestion | None = None
    assistant_message: str | None = None

    @property
    def handled(self) -> bool:
        return bool(self.terms or self.next_question or self.assistant_message)


def deadline_question(template: Template, speaker_role: Role | None, day: date | None = None) -> str:
    action = DEADLINES[template][1]
    actor = "вы должны" if speaker_role == "payer" else f"{ROLE_NAMES[template]['payer']} должен"
    when = f" {day:%d.%m.%Y}" if day is not None else ""
    return f"До какого времени{when} {actor} {action}?"


def late_policy_question(available: Mapping[str, str]) -> tuple[ActiveQuestion, str]:
    """Use display labels supplied by the active Backend policy registry."""
    options = dict(enumerate(available, 1))
    options[len(options) + 1] = None
    lines = ["Что делаем при просрочке?"]
    lines.extend(f"{number} — {available[key] if key is not None else 'свои условия'}"
                 for number, key in options.items())
    lines.append("Напишите номер или опишите условия своими словами.")
    return ActiveQuestion("late_policy_preset", choices=options), "\n".join(lines)


def build_interview_context(
    *,
    template: Template,
    creator_role: Role,
    speaker_role: Role,
    active_question: ActiveQuestion | None,
    resolved_terms: Mapping[str, int | str] | None = None,
    timezone_name: str | None = None,
    available_late_policies: Mapping[str, str] | None = None,
) -> dict:
    """Call only with roles from the authorized deal record."""
    labels = ROLE_NAMES[template]
    speaker_name = labels[speaker_role]
    _ = labels[creator_role]  # Reject corrupt roles rather than guessing.
    counterparty = "payee" if speaker_role == "payer" else "payer"
    question = asdict(active_question) if active_question else None
    if question and active_question.local_date:
        question["local_date"] = active_question.local_date.isoformat()
    return {
        "template": template,
        "creator_role": creator_role,
        "speaker_role": speaker_role,
        "speaker_label": speaker_name,
        "counterparty_role": counterparty,
        "counterparty_label": labels[counterparty],
        "active_question": question,
        "resolved_terms": dict(resolved_terms or {}),
        "timezone": timezone_name,
        "available_late_policies": dict(available_late_policies or {}),
    }


def _interpret_handover(
    text: str, question: ActiveQuestion, speaker: Role | None,
    starts_at: datetime | None, local_zone: tzinfo | None,
) -> Resolution:
    if SAME_DAY.fullmatch(text):
        if starts_at is None or starts_at.utcoffset() is None:
            return Resolution(next_question=ActiveQuestion('starts_at'), assistant_message="С какой даты начинается аренда?")
        if local_zone is None:
            return Resolution(next_question=question, assistant_message="В каком часовом поясе день начала аренды?")
        day = starts_at.astimezone(local_zone).date()
        return Resolution(next_question=ActiveQuestion(question.field, local_date=day),
                          assistant_message=deadline_question("rental", speaker, day))

    clock = CLOCK.fullmatch(text)
    day = question.local_date
    end_of_day = text.rstrip(".!") in {"до конца дня", "к концу дня"}
    if day is None or local_zone is None or not (clock or end_of_day):
        return Resolution()
    if clock:
        wall_time = datetime.combine(day, time(int(clock[1]), int(clock[2])))
    else:
        wall_time = datetime.combine(day + timedelta(days=1), time.min)
    earlier = wall_time.replace(tzinfo=local_zone, fold=0)
    later = wall_time.replace(tzinfo=local_zone, fold=1)
    if earlier.utcoffset() != later.utcoffset():
        return Resolution(next_question=question,
                          assistant_message="Укажите время с точным смещением UTC: в этот день меняется местное время.")
    instant = earlier.astimezone(timezone.utc)
    if starts_at is not None and starts_at.utcoffset() is not None and instant <= starts_at:
        return Resolution(next_question=question,
                          assistant_message="Укажите время позже начала аренды.")
    return Resolution(terms={question.field: instant.isoformat().replace("+00:00", "Z")})


def resolve_short_answer(
    text: str,
    *,
    template: Template,
    question: ActiveQuestion | None,
    speaker: Role | None,
    payment_day_range: tuple[int, int] | None = None,
    starts_at: datetime | None = None,
    local_zone: tzinfo | None = None,
    virtual_now: datetime | None = None,
) -> Resolution:
    """Handle unambiguous replies. An empty Resolution delegates the full text to the LLM."""
    if question is None:
        return Resolution()
    text = " ".join(text.casefold().replace("ё", "е").split()).rstrip(".!")
    if template == "rental" and question.field == "starts_at" and virtual_now is not None:
        delay = re.fullmatch(r"(?:сегодня )?через (?:(\d{1,3}|одну) )?минут(?:у|ы)?", text)
        if delay and virtual_now.utcoffset() is not None:
            minutes = 1 if delay[1] in (None, "одну") else int(delay[1])
            target = virtual_now.astimezone(timezone.utc) + timedelta(minutes=minutes)
            if text.startswith("сегодня") and local_zone and target.astimezone(local_zone).date() != virtual_now.astimezone(local_zone).date():
                return Resolution(next_question=question, assistant_message="Это уже следующий день. Уточните дату и время начала аренды.")
            return Resolution(terms={"starts_at":target.isoformat().replace("+00:00","Z")})
    if template == "rental" and question.field in ("starts_at","ends_at_exclusive") and local_zone:
        match = re.fullmatch(r"(?:до )?(\d{1,2})\.(\d{2})(\.?)(\d{4})[ ,]+(?:в )?(\d{1,2})[:.](\d{2})", text)
        if match:
            d,m,sep,y,h,minute = match.groups()
            try:
                local = datetime(int(y),int(m),int(d),int(h),int(minute),tzinfo=local_zone)
            except ValueError:
                return Resolution(next_question=question, assistant_message="Такой даты или времени нет. Уточните дату и время.")
            if local.utcoffset() != local.replace(fold=1).utcoffset():
                return Resolution(next_question=question, assistant_message="Уточните время с точным смещением UTC.")
            instant = local.astimezone(timezone.utc)
            if not sep and (question.field=="starts_at" or not starts_at or instant > starts_at):
                return Resolution(next_question=question, assistant_message="В дате пропущена точка. Повторите дату в формате ДД.ММ.ГГГГ ЧЧ:ММ.")
            return Resolution(terms={question.field:instant.isoformat().replace("+00:00","Z")})
    if question.field == DEADLINES[template][0] and local_zone is not None:
        relative = re.fullmatch(
            r"(?:(?:до|к) )?(сегодня|завтра|послезавтра)(?:,? (.+))?", text
        )
        day = question.local_date
        if relative:
            if virtual_now is None or virtual_now.utcoffset() is None:
                return Resolution()
            offset = {"сегодня": 0, "завтра": 1, "послезавтра": 2}[relative[1]]
            day = virtual_now.astimezone(local_zone).date() + timedelta(days=offset)
            text = relative[2] or ""
        if day is not None:
            pending = ActiveQuestion(question.field, local_date=day)
            if not text and relative:
                label = "по Екатеринбургу" if str(local_zone) == "Asia/Yekaterinburg" else str(local_zone)
                return Resolution(next_question=pending, assistant_message=(
                    f"{day:%d.%m.%Y}, {label}. {deadline_question(template, speaker)}"))
            hour = re.fullmatch(r"(?:(?:в|до|к) )?(\d{1,2})(?::(\d{2}))?(?: час(?:а|ов)?)?", text)
            if hour:
                h, m = int(hour[1]), int(hour[2] or 0)
                if h > 23 or m > 59:
                    return Resolution(next_question=pending, assistant_message=f"На {day:%d.%m.%Y} укажите время от 00:00 до 23:59.")
                text = f"{h:02}:{m:02}"
            if CLOCK.fullmatch(text) or text in {"до конца дня", "к концу дня"}:
                result = _interpret_handover(text, pending, speaker, starts_at, local_zone)
                if result.terms and virtual_now is not None:
                    instant = datetime.fromisoformat(result.terms[question.field])
                    if instant <= virtual_now:
                        return Resolution(next_question=pending, assistant_message=(
                            f"Это время уже прошло по часам сделки. Укажите более позднее время на {day:%d.%m.%Y} или другую дату."))
                return result
            if relative:
                return Resolution()  # Let the model handle explicit zones and multi-field edits.
    if template != "rental":
        return Resolution()
    if question.field == "handover_deadline_at":
        return _interpret_handover(text, question, speaker, starts_at, local_zone)
    number = NUMBER.fullmatch(text)
    if not number:
        return Resolution()
    value = int(number[1])
    if question.field == "payment_day" and payment_day_range is not None:
        low, high = payment_day_range
        if not low <= value <= high:
            return Resolution(next_question=question,
                              assistant_message=f"Укажите число месяца от {low} до {high}.")
        return Resolution(terms={question.field: value})
    if question.field == "late_policy_preset" and question.choices:
        if value not in question.choices:
            return Resolution(next_question=question,
                              assistant_message="Выберите один из показанных номеров или опишите своё правило.")
        selected = question.choices[value]
        if selected is None:
            return Resolution(next_question=ActiveQuestion(question.field),
                              assistant_message="Опишите своими словами, что должно происходить при просрочке.")
        return Resolution(terms={question.field: selected})
    return Resolution()
