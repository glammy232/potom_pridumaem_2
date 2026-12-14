import laptop from "./assets/laptop.png";
import apartment from "./assets/apartment.png";
import website from "./assets/website.png";
import repair from "./assets/repair.png";
import type { FinanceOverview } from "../../api/finance";
import type { Deal } from "../../api/types";
import type { Listing, MarketplaceState } from "./types";
const at = "2026-12-10T07:42:00Z";
const photo = (src: string, name: string) => [
  { id: name, src, name: "Демонстрационное изображение" },
];
const listing = (
  id: string,
  ownerId: string,
  ownerName: string,
  template: Listing["template"],
  title: string,
  amountRub: string,
  src: string,
  description: string,
): Listing => ({
  id,
  ownerId,
  ownerName,
  template,
  title,
  amountRub,
  description,
  priceFrom: template === "service",
  city: "Екатеринбург",
  location: "Центр",
  serviceMode: "local",
  status: "published",
  photos: photo(src, id),
  updatedAt: at,
});
export function initialMarketplaceState(): MarketplaceState {
  return {
    schemaVersion: 2,
    user: { id: "preview-kirill", login: "kirill", fullName: "" },
    listings: [
      listing(
        "laptop",
        "maria",
        "Иванова Мария Сергеевна",
        "sale",
        "Lenovo IdeaPad 5, 16″",
        "45000",
        laptop,
        "Ноутбук в отличном состоянии: 16 ГБ оперативной памяти, SSD 512 ГБ. Зарядное устройство в комплекте. Можно осмотреть и проверить при встрече. Передача в центре Екатеринбурга, время обсудим в чате.",
      ),
      {
        ...listing(
          "apartment",
          "alexey",
          "Петров Алексей Игоревич",
          "rental",
          "Студия у метро Чкаловская",
          "32000",
          apartment,
          "Светлая студия 28 м², мебель и бытовая техника. Для длительного проживания. Ежемесячная оплата 32 000 ₽, залог 16 000 ₽. Коммунальные платежи и дату заселения обсудим отдельно.",
        ),
        location: "Ботанический",
      },
      {
        ...listing(
          "website",
          "anna",
          "Смирнова Анна Павловна",
          "service",
          "Сайт для вашего бизнеса",
          "30000",
          website,
          "Создам сайт для небольшой компании: структура, адаптивный дизайн и разработка. Работаю удалённо. Конечную стоимость, объём страниц, критерии приёмки и срок согласуем до оформления договора.",
        ),
        city: "",
        location: "",
        serviceMode: "remote",
      },
      listing(
        "repair",
        "dmitry",
        "Кузнецов Дмитрий Олегович",
        "service",
        "Ремонт и отделка квартиры",
        "2500",
        repair,
        "Выполняю отделочные работы в Екатеринбурге. Цена указана от 2 500 ₽ за м², зависит от состояния помещения и объёма. До начала работы согласуем состав работ и точную общую стоимость.",
      ),
      {
        ...listing(
          "my-site",
          "preview-kirill",
          "Шалыгин Кирилл",
          "service",
          "Разработка сайтов на React",
          "35000",
          website,
          "Разработка сайтов и веб-интерфейсов. Адаптивная вёрстка, интеграция с вашим API. Работаю удалённо; перед началом согласуем объём и сроки.",
        ),
        city: "",
        location: "",
        serviceMode: "remote",
      },
      {
        ...listing(
          "my-draft",
          "preview-kirill",
          "",
          "sale",
          "Монитор LG 27″",
          "18000",
          laptop,
          "",
        ),
        status: "draft",
        photos: [],
      },
    ],
    conversations: [
      {
        id: "maria-chat",
        listingId: "laptop",
        peerId: "maria",
        peerName: "Иванова Мария Сергеевна",
        title: "Lenovo IdeaPad 5, 16″",
        unread: 1,
        assistantMessages: [],
        messages: [
          {
            id: "m1",
            senderId: "preview-kirill",
            kind: "text",
            text: "Здравствуйте! Ноутбук ещё в продаже?",
            createdAt: "2026-12-10T07:35:00Z",
          },
          {
            id: "m2",
            senderId: "maria",
            kind: "text",
            text: "Да, можно посмотреть в центре. Ноутбук с зарядным устройством.",
            createdAt: "2026-12-10T07:36:00Z",
          },
          {
            id: "m3",
            senderId: "preview-kirill",
            kind: "text",
            text: "Готов забрать за 45 000 ₽. Давайте завтра встретимся и проверим его?",
            createdAt: "2026-12-10T07:39:00Z",
          },
          {
            id: "m4",
            senderId: "maria",
            kind: "text",
            text: "Да, за 45 тысяч готова отдать. Встреча завтра в 18:00 у Гринвича. После проверки подтвердите получение.",
            createdAt: at,
          },
        ],
      },
      {
        id: "alexey-chat",
        listingId: "apartment",
        peerId: "alexey",
        peerName: "Петров Алексей Игоревич",
        title: "Студия у Чкаловской",
        unread: 1,
        assistantMessages: [],
        contract: {
          id: "104",
          title: "Аренда студии",
          status: "Ожидает подписи",
        },
        messages: [
          {
            id: "a1",
            senderId: "alexey",
            kind: "text",
            text: "Отправил договор. Посмотрите условия перед подписью.",
            createdAt: "2026-12-10T06:20:00Z",
          },
          {
            id: "a2",
            senderId: null,
            kind: "contract",
            text: "Договор №104 · Аренда студии · Ожидает подписи",
            contractId: "104",
            createdAt: "2026-12-10T06:21:00Z",
          },
        ],
      },
      {
        id: "anna-chat",
        listingId: null,
        peerId: "anna",
        peerName: "Смирнова Анна Павловна",
        title: "Сайт для студии",
        unread: 0,
        assistantMessages: [],
        contract: { id: "98", title: "Сайт для студии", status: "Действует" },
        messages: [
          {
            id: "n1",
            senderId: "anna",
            kind: "text",
            text: "Главную страницу согласовали. Договор доступен в карточке сделки.",
            createdAt: "2026-12-09T12:00:00Z",
          },
        ],
      },
    ],
  };
}
export const previewFinance: FinanceOverview = {
  as_of: at,
  available_minor: 8_450_000,
  reserved_minor: 4_800_000,
  incoming_reserved_minor: 0,
  entries: [],
  events: [],
  reserves: [],
  demo: true,
};
export const previewDeals: Deal[] = [];
