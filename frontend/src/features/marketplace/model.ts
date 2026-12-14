import type { Template } from "../../api/types";
import type {
  Conversation,
  DraftField,
  Listing,
  ListingErrors,
  MarketplaceState,
  MarketplaceUser,
} from "./types";

export const MAX_PHOTOS = 6;
export const MAX_PHOTO_BYTES = 5 * 1024 * 1024;
export const PHOTO_TYPES = ["image/jpeg", "image/png", "image/webp"];
export const categoryNames: Record<Template, string> = {
  sale: "Продажа",
  rental: "Аренда",
  service: "Услуги",
};
export const sellerRoles: Record<Template, string> = {
  sale: "Продавец",
  rental: "Арендодатель",
  service: "Исполнитель",
};
export const contactLabels: Record<Template, string> = {
  sale: "Связаться с продавцом",
  rental: "Связаться с арендодателем",
  service: "Связаться с исполнителем",
};
export function hasFullName(value: string) {
  return value.trim().split(/\s+/).filter(Boolean).length >= 2;
}
export function rubles(value: string) {
  const clean = value.trim().replace(/[ \u00a0\u202f]/g, "");
  return /^\d+(?:[.,]\d{1,2})?$/.test(clean)
    ? Number(clean.replace(",", "."))
    : NaN;
}
export function priceLabel(listing: Listing) {
  const n = rubles(listing.amountRub);
  return `${listing.priceFrom ? "от " : ""}${Number.isFinite(n) ? new Intl.NumberFormat("ru-RU").format(n) : "Цена не указана"}${Number.isFinite(n) ? " ₽" : ""}${listing.template === "rental" ? " / месяц" : ""}`;
}
export function locationLabel(listing: Listing) {
  return listing.template === "service" && listing.serviceMode === "remote"
    ? "Удалённо · любой город"
    : [listing.city, listing.location].filter(Boolean).join(" · ");
}
export function validatePublication(
  listing: Listing,
  user: MarketplaceUser,
): ListingErrors {
  const errors: ListingErrors = {};
  if (!hasFullName(user.fullName))
    errors.profile = "Укажите фамилию и имя в профиле. Отчество — при наличии.";
  if (listing.title.trim().length < 5)
    errors.title = "Добавьте понятное название от 5 символов.";
  if (listing.description.trim().length < 20)
    errors.description = "Опишите предложение подробнее: минимум 20 символов.";
  if (
    !Number.isFinite(rubles(listing.amountRub)) ||
    rubles(listing.amountRub) <= 0 ||
    rubles(listing.amountRub) > 10_000_000
  )
    errors.amountRub = "Укажите цену от 0,01 до 10 000 000 ₽.";
  if (
    !(listing.template === "service" && listing.serviceMode === "remote") &&
    !listing.city.trim()
  )
    errors.city = "Укажите местоположение.";
  return errors;
}
export function photoError(file: Pick<File, "type" | "size">) {
  return !PHOTO_TYPES.includes(file.type)
    ? "Поддерживаются JPG, PNG и WebP."
    : file.size > MAX_PHOTO_BYTES
      ? "Изображение должно быть не больше 5 МБ."
      : null;
}
export function visibleListings(
  listings: Listing[],
  category: string,
  city: string,
  format: string,
  query: string,
) {
  return listings.filter(
    (l) =>
      l.status === "published" &&
      (category === "all" || l.template === category) &&
      (category !== "service" ||
        format === "all" ||
        (format === "remote" && l.serviceMode !== "local") ||
        (format === "local" && l.serviceMode !== "remote")) &&
      (city === "all" ||
        l.city === city ||
        (l.template === "service" &&
          l.serviceMode !== "local" &&
          (category !== "service" || format !== "local"))) &&
      `${l.title} ${l.description}`
        .toLocaleLowerCase("ru")
        .includes(query.toLocaleLowerCase("ru")),
  );
}
export function openListingConversation(
  state: MarketplaceState,
  listing: Listing,
): Conversation {
  if (listing.ownerId === state.user.id)
    throw new Error("Нельзя начать чат с самим собой.");
  if (listing.status !== "published")
    throw new Error("Объявление больше не опубликовано.");
  return (
    state.conversations.find(
      (c) => c.listingId === listing.id && c.peerId === listing.ownerId,
    ) || {
      id: crypto.randomUUID(),
      listingId: listing.id,
      peerId: listing.ownerId,
      peerName: listing.ownerName,
      title: listing.title,
      unread: 0,
      messages: [],
      assistantMessages: [],
    }
  );
}
export function appendPeerMessage(
  conversation: Conversation,
  senderId: string,
  text: string,
): Conversation {
  if (!text.trim() || text.length > 8000)
    throw new Error("Сообщение должно содержать от 1 до 8 000 символов.");
  return {
    ...conversation,
    messages: [
      ...conversation.messages,
      {
        id: crypto.randomUUID(),
        senderId,
        kind: "text",
        text: text.trim(),
        createdAt: new Date().toISOString(),
      },
    ],
  };
}
export function newListing(user: MarketplaceUser): Listing {
  return {
    id: crypto.randomUUID(),
    ownerId: user.id,
    ownerName: user.fullName,
    template: "sale",
    title: "",
    description: "",
    amountRub: "",
    priceFrom: false,
    city: "Екатеринбург",
    location: "",
    serviceMode: "local",
    status: "draft",
    photos: [],
    updatedAt: new Date().toISOString(),
  };
}
export const draftFields: Record<Template, DraftField[]> = {
  sale: [
    { key: "subject", label: "Предмет сделки" },
    {
      key: "amount_rub",
      label: "Цена договора, ₽",
      type: "number",
      min: 0.01,
      max: 10_000_000,
    },
    {
      key: "confirmation_deadline_at",
      label: "Подтверждение получения до",
      type: "datetime-local",
      help: "Это срок подтверждения, а не время встречи.",
    },
  ],
  service: [
    { key: "subject", label: "Какая работа выполняется" },
    {
      key: "amount_rub",
      label: "Стоимость работы, ₽",
      type: "number",
      min: 0.01,
      max: 10_000_000,
    },
    { key: "acceptance_criteria", label: "Критерии приёмки", type: "textarea" },
    {
      key: "acceptance_deadline_at",
      label: "Подтверждение результата до",
      type: "datetime-local",
    },
  ],
  rental: [
    { key: "subject", label: "Объект аренды" },
    { key: "property_address", label: "Полный адрес объекта" },
    { key: "starts_at", label: "Начало аренды", type: "datetime-local" },
    {
      key: "rental_duration_months",
      label: "Срок аренды, месяцев",
      type: "number",
      min: 1,
      max: 12,
    },
    {
      key: "monthly_amount_rub",
      label: "Ежемесячный платёж, ₽",
      type: "number",
      min: 0.01,
      max: 10_000_000,
    },
    {
      key: "deposit_rub",
      label: "Залог, ₽",
      type: "number",
      min: 0,
      max: 10_000_000,
    },
    {
      key: "payment_day",
      label: "День платежа",
      type: "number",
      min: 1,
      max: 31,
    },
    {
      key: "handover_deadline_at",
      label: "Подтверждение передачи ключей до",
      type: "datetime-local",
    },
  ],
};
export function draftFieldErrors(
  template: Template,
  fields: Record<string, string>,
): Record<string, string> {
  const errors: Record<string, string> = {};
  for (const f of draftFields[template]) {
    const value = fields[f.key]?.trim();
    if (!value) errors[f.key] = "Нужно уточнить.";
    else if (
      f.type === "number" &&
      (!Number.isFinite(Number(value)) ||
        Number(value) < (f.min ?? 0) ||
        Number(value) > (f.max ?? Infinity))
    )
      errors[f.key] = "Проверьте сумму или допустимый диапазон.";
    else if (
      f.type === "number" &&
      !f.key.endsWith("_rub") &&
      !Number.isInteger(Number(value))
    )
      errors[f.key] = "Укажите целое число.";
    else if (
      f.type === "number" &&
      f.key.endsWith("_rub") &&
      !/^\d+(\.\d{1,2})?$/.test(value)
    )
      errors[f.key] = "Допустимы только рубли и две цифры копеек.";
    else if (f.type === "datetime-local" && !Number.isFinite(Date.parse(value)))
      errors[f.key] = "Проверьте дату и время.";
  }
  if (
    template === "rental" &&
    fields.starts_at &&
    fields.handover_deadline_at &&
    fields.handover_deadline_at <= fields.starts_at
  )
    errors.handover_deadline_at = "Срок должен быть позже начала аренды.";
  return errors;
}

/** Preview adapter: hydrate the fixed example once, retaining manual work on re-entry. */
export function prepareChatContract(
  conversation: Conversation,
  listing?: Listing,
): Conversation {
  if (conversation.draft) return conversation;
  const messages = conversation.messages.filter(
    (message) => message.kind === "text",
  );
  const knownExample =
    conversation.id === "maria-chat" &&
    messages.length === 4 &&
    messages.some((message) => message.id === "m3") &&
    messages.some((message) => message.id === "m4");
  const template = listing?.template || "service";
  const fields: Record<string, string> = {
    subject: listing?.title || conversation.title,
  };
  if (knownExample) fields.amount_rub = "45000";
  const missing = draftFields[template].find(
    (field) => draftFieldErrors(template, fields)[field.key],
  );
  return {
    ...conversation,
    draft: {
      id: crypto.randomUUID(),
      template,
      fields,
      confirmed: false,
      saved: false,
      sourceMessageIds: messages.map((message) => message.id),
      sourceMessageCount: messages.length,
    },
    assistantMessages: [
      {
        id: crypto.randomUUID(),
        role: "assistant",
        text:
          `В черновик перенесены условия:\n• Предмет: ${fields.subject} (из объявления).` +
          (knownExample
            ? "\n• Цена: 45 000 ₽ (из переписки)."
            : "\nВ этом демо произвольные сообщения не распознаются автоматически.") +
          "\nПроверьте эти данные. Остальные условия уточним по одному; несогласованные значения не подставляются.",
      },
      {
        id: crypto.randomUUID(),
        role: "assistant",
        text: missing
          ? questionForField(missing.key, missing.label)
          : "Обязательные условия собраны. Проверьте их перед подготовкой черновика.",
      },
    ],
  };
}
function questionForField(key: string, label: string) {
  if (key === "confirmation_deadline_at")
    return "До какого момента нужно подтвердить получение? Время встречи не заменяет этот срок. Укажите дату и время, например 12.12.2026 20:00.";
  if (key.endsWith("_at"))
    return `${label}? Укажите дату и время, например 12.12.2026 20:00.`;
  if (key.endsWith("_rub")) return `${label}? Напишите точную сумму в рублях.`;
  return `${label}? Напишите значение или заполните поле в условиях договора.`;
}
/** Guided local demo only. A production adapter delegates interviewing to the server's AI session. */
export function answerContractQuestion(
  conversation: Conversation,
  answer: string,
): Conversation {
  const draft = conversation.draft;
  if (!draft || !answer.trim() || answer.length > 8000)
    throw new Error("Сначала откройте подготовку договора и введите ответ.");
  const errors = draftFieldErrors(draft.template, draft.fields);
  const active = draftFields[draft.template].find((field) => errors[field.key]);
  let fields = draft.fields;
  let response: string;
  if (!active)
    response =
      "Все обязательные поля заполнены. Проверьте условия и подтвердите их справа. Для изменения конкретного условия отредактируйте его поле.";
  else {
    let value = answer.trim();
    if (active.type === "datetime-local") {
      const date = /^(\d{2})\.(\d{2})\.(\d{4})\s+(\d{2}):(\d{2})$/.exec(value);
      if (date)
        value = `${date[3]}-${date[2]}-${date[1]}T${date[4]}:${date[5]}`;
      if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value)) value = "";
    } else if (active.type === "number")
      value = value.replace(/[ \u00a0\u202f]/g, "").replace(",", ".");
    const candidate = { ...draft.fields, [active.key]: value };
    if (!value || draftFieldErrors(draft.template, candidate)[active.key])
      response = `Не удалось заполнить поле «${active.label}». ${questionForField(active.key, active.label)}`;
    else {
      fields = candidate;
      const next = draftFields[draft.template].find(
        (field) => draftFieldErrors(draft.template, fields)[field.key],
      );
      response =
        `Сохранил: ${active.label.toLowerCase()} — ${answer.trim()}. ` +
        (next
          ? questionForField(next.key, next.label)
          : "Обязательные условия собраны. Проверьте их и подтвердите перед подготовкой черновика.");
    }
  }
  return {
    ...conversation,
    draft:
      fields === draft.fields
        ? draft
        : { ...draft, fields, confirmed: false, saved: false },
    assistantMessages: [
      ...conversation.assistantMessages,
      { id: crypto.randomUUID(), role: "user", text: answer.trim() },
      { id: crypto.randomUUID(), role: "assistant", text: response },
    ],
  };
}
