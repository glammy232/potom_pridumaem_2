import {plural} from '../../components/ui';
import { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowUpRight,
  Bot,
  Camera,
  Check,
  ChevronRight,
  ChevronLeft,
  FileText,
  Globe,
  ImagePlus,
  MapPin,
  MessageCircle,
  MoreHorizontal,
  Pencil,
  Plus,
  Search,
  Send,
  ShieldCheck,
  Sparkles,
  UserRound,
  X,
} from "lucide-react";
import type { Template } from "../../api/types";
import { Button, Dialog, Notice, templateIcons } from "../../components/ui";
import type {
  ContractDraft,
  Conversation,
  Listing,
  ListingErrors,
  MarketplaceProps,
  MarketplaceUser,
} from "./types";
import {
  appendPeerMessage,
  prepareChatContract,
  answerContractQuestion,
  categoryNames,
  contactLabels,
  draftFieldErrors,
  draftFields,
  hasFullName,
  locationLabel,
  MAX_PHOTOS,
  newListing,
  openListingConversation,
  photoError,
  priceLabel,
  sellerRoles,
  validatePublication,
  visibleListings,
} from "./model";
import "./marketplace.css";

const now = () => new Date().toISOString();
const initials = (name: string) =>
  name
    .split(/\s+/)
    .slice(0, 2)
    .map((p) => p[0])
    .join("");
const time = (stamp: string) =>
  new Date(stamp).toLocaleTimeString("ru-RU", {
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "Asia/Yekaterinburg",
  });
const shortName = (name: string) => name.split(" ").slice(0, 2).join(" ");
function contractNumber(id: string) {
  return /^[0-9a-f]{8}-[0-9a-f-]{27}$/i.test(id) ? id.slice(0, 8).toUpperCase() : id;
}
function contractStatus(status: string) {
  const labels: Record<string, string> = {
    draft: "Черновик", interviewing: "Уточнение условий", generating: "Проверка договора",
    verified: "Готов к отправке", awaiting_approval: "Ожидает подтверждения", ready: "Подтверждён",
    active: "Действует", disputed: "Спор", completed: "Завершён", cancelled: "Отменён",
    defaulted: "Прекращён", rejected: "Нужны исправления",
  };
  return labels[status] || (/[а-яё]/i.test(status) ? status : "Договор");
}
function chatPreview(text: string) {
  return text.replace(/№([0-9a-f]{8}-[0-9a-f-]{27})/gi, (_, id: string) => `№${contractNumber(id)}`);
}

function Empty({
  title,
  text,
  children,
}: {
  title: string;
  text: string;
  children?: React.ReactNode;
}) {
  return (
    <div className="mp-empty">
      <Search size={28} />
      <h2>{title}</h2>
      <p>{text}</p>
      {children}
    </div>
  );
}
function Tabs({
  items,
  value,
  onChange,
  label,
}: {
  items: [string, string][];
  value: string;
  onChange: (value: string) => void;
  label: string;
}) {
  return (
    <div className="mp-tabs" role="group" aria-label={label}>
      {items.map(([id, title]) => (
        <button
          key={id}
          type="button"
          className={id === value ? "selected" : ""}
          aria-pressed={id === value}
          onClick={() => onChange(id)}
        >
          {title}
        </button>
      ))}
    </div>
  );
}
function ListingImage({
  listing,
  className = "",
}: {
  listing: Listing;
  className?: string;
}) {
  return listing.photos[0] ? (
    <img
      className={`mp-photo ${className}`}
      src={listing.photos[0].src}
      alt={listing.title || "Изображение объявления"}
    />
  ) : (
    <div className={`mp-no-photo ${className}`}>
      <Camera size={32} aria-label="Без фотографии" />
    </div>
  );
}

export function Marketplace({
  state,
  route,
  navigate,
  onChange,
  onCreateDraft,
  live,
}: MarketplaceProps) {
  const [notice, setNotice] = useState("");
  const [profileOpen, setProfileOpen] = useState(false);
  const [profileName, setProfileName] = useState(state.user.fullName);
  const [profileError, setProfileError] = useState("");
  const [contractInfo, setContractInfo] = useState("");
  useEffect(() => {
    if (!notice) return;
    const t = setTimeout(() => setNotice(""), 5000);
    return () => clearTimeout(t);
  }, [notice]);
  const parts = route.replace(/^\//, "").split("/");
  const listing = state.listings.find((l) => l.id === parts[1]);
  const saveListing = (next: Listing) => {
    if (live) return live.saveListing(next);
    onChange({
      ...state,
      listings: state.listings.some((l) => l.id === next.id)
        ? state.listings.map((l) => (l.id === next.id ? next : l))
        : [next, ...state.listings],
    });
    return next;
  };
  const updateConversation = (conversation: Conversation) =>
    onChange({
      ...state,
      conversations: state.conversations.some((c) => c.id === conversation.id)
        ? state.conversations.map((c) =>
            c.id === conversation.id ? conversation : c,
          )
        : [conversation, ...state.conversations],
    });
  const openChat = async (offer: Listing) => {
    try {
      if (live) { navigate(`/chats/${await live.contact(offer)}`); return; }
      const conversation = openListingConversation(state, offer);
      if (!state.conversations.some((c) => c.id === conversation.id))
        updateConversation(conversation);
      navigate(`/chats/${conversation.id}`);
    } catch (e) {
      setNotice((e as Error).message);
    }
  };
  return (
    <div className="marketplace">
      {parts[0] === "listings" && (
        <Listings
          state={state}
          mine={parts[1] === "mine"}
          navigate={navigate}
          save={saveListing}
          remove={live?.deleteListing}
        />
      )}
      {parts[0] === "listing" &&
        (parts[1] === "new" || parts[2] === "edit") && (
          <ListingEditor
            key={listing?.id || "new"}
            initial={listing || newListing(state.user)}
            user={state.user}
            save={saveListing}
            navigate={navigate}
            openProfile={() => {
              setProfileName(state.user.fullName);
              setProfileOpen(true);
            }}
          />
        )}
      {parts[0] === "listing" &&
        parts[1] !== "new" &&
        parts[2] !== "edit" &&
        (listing ? (
          <ListingDetail
            listing={listing}
            own={listing.ownerId === state.user.id}
            navigate={navigate}
            onContact={() => openChat(listing)}
          />
        ) : (
          <Empty
            title="Объявление не найдено"
            text="Вернитесь в каталог и выберите другое предложение."
          >
            <Button onClick={() => navigate("/listings/public")}>
              К объявлениям
            </Button>
          </Empty>
        ))}
      {parts[0] === "chats" && parts[2] !== "assistant" && (
        <Chats
          state={state}
          id={parts[1]}
          navigate={navigate}
          update={updateConversation}
          openContract={live?.openContract || setContractInfo}
          hideConversation={live?.hideConversation}
          beginContract={live?.begin}
        />
      )}
      {(parts[0] === "compose" ||
        (parts[0] === "chats" && parts[2] === "assistant")) && (
        <ContractComposer
          key={parts[1]}
          conversation={state.conversations.find((c) => c.id === parts[1])}
          state={state}
          navigate={navigate}
          update={updateConversation}
          createDraft={onCreateDraft}
        />
      )}
      {notice && (
        <div className="mp-toast" role="status">
          {notice}
        </div>
      )}
      <Dialog
        open={profileOpen}
        onClose={() => setProfileOpen(false)}
        title="Заполните ФИО для публикации"
      >
        <p className="mp-dialog-copy">
          Посетители увидят фамилию и имя автора. Отчество укажите при наличии.
          Это данные профиля, а не подтверждение личности.
        </p>
        <form
          className="account-form"
          onSubmit={(e) => {
            e.preventDefault();
            if (!hasFullName(profileName)) {
              setProfileError("Укажите как минимум фамилию и имя.");
              return;
            }
            onChange({
              ...state,
              user: {
                ...state.user,
                fullName: profileName.trim().replace(/\s+/g, " "),
              },
            });
            setProfileError("");
            setProfileOpen(false);
            setNotice(
              "ФИО сохранено. Проверьте объявление и нажмите «Опубликовать».",
            );
          }}
        >
          <label className="answer-field">
            Фамилия, имя, отчество
            <input
              value={profileName}
              onChange={(e) => setProfileName(e.target.value)}
              autoComplete="name"
              maxLength={160}
              placeholder="Иванов Иван Иванович"
              autoFocus
            />
          </label>
          {profileError && (
            <p className="field-error" role="alert">
              {profileError}
            </p>
          )}
          <Button type="submit">Сохранить и продолжить</Button>
        </form>
      </Dialog>
      <Dialog
        open={!!contractInfo}
        onClose={() => setContractInfo("")}
        title="Договор"
      >
        <p className="mp-dialog-copy">{contractInfo}</p>
        <Notice>
          В основном приложении здесь открывается существующая страница
          договора. Макет не подписывает договоры и не перемещает деньги.
        </Notice>
        <div className="dialog-actions">
          <Button onClick={() => setContractInfo("")}>Понятно</Button>
        </div>
      </Dialog>
    </div>
  );
}

function Listings({
  state,
  mine,
  navigate,
  save,
  remove,
}: {
  remove?: (id:string)=>Promise<void>;
  state: MarketplaceProps["state"];
  mine: boolean;
  navigate: MarketplaceProps["navigate"];
  save: (listing: Listing) => void | Listing | Promise<Listing>;
}) {
  const [favorites, setFavorites] = useState<string[]>(() => {
    try { return JSON.parse(localStorage.getItem("payscrow-alt-favorites") || "[]"); } catch { return []; }
  });
  useEffect(()=>{sessionStorage.setItem("catalog-return",mine?"/listings/mine":"/listings/public");},[mine]);
  const catalogKey="catalog-view:"+state.user.id+":"+(mine?"mine":"public");
  const readCatalog=()=>{try{return JSON.parse(sessionStorage.getItem(catalogKey)||"{}");}catch{return {};}};
  const [onlyFavorites, setOnlyFavorites] = useState(()=>readCatalog().onlyFavorites||false);
  const [sort, setSort] = useState<string>(()=>readCatalog().sort||"default");
  const toggleFavorite = (id: string) => {
    const next = favorites.includes(id) ? favorites.filter((item) => item !== id) : [...favorites, id];
    setFavorites(next);
    try { localStorage.setItem("payscrow-alt-favorites", JSON.stringify(next)); } catch {}
  };
  const [category, setCategory] = useState<string>(()=>readCatalog().category||"all");
  const [query, setQuery] = useState<string>(()=>readCatalog().query||"");
  const [city, setCity] = useState<string>(()=>readCatalog().city||"Екатеринбург");
  const [format, setFormat] = useState<string>(()=>readCatalog().format||"all");
  const [status, setStatus] = useState<string>(()=>readCatalog().status||"all");
  useEffect(()=>{sessionStorage.setItem(catalogKey,JSON.stringify({onlyFavorites,sort,category,query,city,format,status}));},[onlyFavorites,sort,category,query,city,format,status,catalogKey]);
  const own = state.listings.filter((l) => l.ownerId === state.user.id);
  const offers = mine
    ? own.filter(
        (l) =>
          (status === "all" || l.status === status) &&
          `${l.title} ${l.description}`
            .toLowerCase()
            .includes(query.toLowerCase()),
      )
    : visibleListings(state.listings, category, city, format, query);
  const displayed = offers.filter((offer) => !onlyFavorites || favorites.includes(offer.id));
  if (sort === "title") displayed.sort((a, b) => a.title.localeCompare(b.title, "ru"));
  if (sort === "recent") displayed.sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));
  const statuses = {
    published: "Опубликовано",
    draft: "Черновик",
    archived: "Снято с публикации",
  };
  return (
    <>
      <div className="page-heading mp-page-heading">
        <div>
          <h1>Объявления</h1>
          <p>
            {mine
              ? "Ваши опубликованные предложения и черновики."
              : "Найдите предложение, обсудите условия и оформите договор."}
          </p>
        </div>
        <Button onClick={() => navigate("/listing/new")}>
          <Plus size={18} />
          Разместить объявление
        </Button>
      </div>
      <Tabs
        label="Раздел объявлений"
        value={mine ? "mine" : "public"}
        items={[
          ["public", "Публичные"],
          ["mine", `Мои объявления · ${own.length}`],
        ]}
        onChange={(tab) => navigate(`/listings/${tab}`)}
      />
      <div className="mp-catalog-toolbar">
        <label className="mp-search">
          <Search size={19} />
          <input
            aria-label="Поиск объявлений"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={mine ? "Найти своё объявление" : "Что вы ищете?"}
          />
          {query && (
            <button
              className="icon-button"
              onClick={() => setQuery("")}
              aria-label="Очистить поиск"
            >
              <X size={16} />
            </button>
          )}
        </label>
        {!mine && (
          <label className="mp-select">
            <MapPin size={17} />
            <select
              aria-label="Город"
              value={city}
              disabled={category === "service" && format === "remote"}
              onChange={(e) => setCity(e.target.value)}
            >
              <option>Екатеринбург</option>
              <option>Москва</option>
              <option value="all">Все города</option>
            </select>
          </label>
        )}
      </div>
      {mine && (
        <div className="mp-filter-line alt-status-filters">
          <label className="mp-select alt-status-select">
            <select aria-label="Показать объявления" value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="all">Все объявления</option>
              <option value="published">Опубликованные</option>
              <option value="draft">Черновики</option>
              <option value="archived">Снятые</option>
            </select>
          </label>
        </div>
      )}
      {!mine && (
        <>
          <div className="mp-filter-line">
            <Tabs
              label="Категория объявления"
              value={category}
              onChange={(value) => {
                setCategory(value);
                setFormat("all");
              }}
              items={[
                ["all", "Все объявления"],
                ["sale", "Продажа"],
                ["rental", "Аренда"],
                ["service", "Услуги"],
              ]}
            />
            <span>{plural(offers.length,'предложение','предложения','предложений')}</span>
          </div>
          {category === "service" && (
            <div className="mp-format">
              <label>
                Формат работы
                <select
                  aria-label="Формат работы"
                  value={format}
                  onChange={(e) => setFormat(e.target.value)}
                >
                  <option value="all">Все форматы</option>
                  <option value="local">На месте</option>
                  <option value="remote">Удалённо</option>
                </select>
              </label>
              <span>
                {format === "remote"
                  ? "Город не ограничивает поиск."
                  : "Местные услуги и удалённые предложения из других городов."}
              </span>
            </div>
          )}
          <p className="mp-location-hint">
            <MapPin size={15} />
            {category === "rental"
              ? "Город относится к объекту аренды, а не к месту проживания автора."
              : category === "service" && format === "remote"
                ? "Удалённые услуги доступны из любого города."
                : "Товары и жильё в выбранном городе. Удалённые услуги — из любого города."}
          </p>
        </>
      )}
      <div className="alt-results-bar">
        <div><h2>{mine ? "Ваши предложения" : onlyFavorites ? "Избранные объявления" : "Предложения для вас"}</h2><span>{plural(displayed.length,'объявление','объявления','объявлений')}</span></div>
        <div className="alt-result-actions">
          {!mine && <button className={`alt-favorites-toggle ${onlyFavorites ? "selected" : ""}`} aria-pressed={onlyFavorites} onClick={() => setOnlyFavorites(!onlyFavorites)}>♡ Избранное · {favorites.length}</button>}
          <label className="alt-sort"><select aria-label="Сортировка объявлений" value={sort} onChange={(e) => setSort(e.target.value)}><option value="default">По умолчанию</option><option value="recent">Сначала новые</option><option value="title">По названию</option></select></label>
        </div>
      </div>
      <div className="mp-listing-grid">
        {displayed.map((offer) => (
          <article className="mp-listing-card" key={offer.id}>

            <a
              href={`#/listing/${offer.id}`}
              onClick={(e) => {
                e.preventDefault();
                navigate(`/listing/${offer.id}`);
              }}
              className="mp-card-photo"
            >
              <ListingImage listing={offer} />
              <span className="mp-category">
                {categoryNames[offer.template]}
              </span>
              {mine && (
                <span className={`mp-status ${offer.status}`}>
                  {statuses[offer.status]}
                </span>
              )}
            </a>
            <div className="mp-card-body">
              <a
                className="mp-card-title"
                href={`#/listing/${offer.id}`}
                onClick={(e) => {
                  e.preventDefault();
                  navigate(`/listing/${offer.id}`);
                }}
              >
                {offer.title || "Без названия"}
              </a>
            {!mine && <button className={`alt-heart ${favorites.includes(offer.id) ? "selected" : ""}`} aria-label={`${favorites.includes(offer.id) ? "Убрать из избранного" : "В избранное"}: ${offer.title}`} aria-pressed={favorites.includes(offer.id)} onClick={() => toggleFavorite(offer.id)}>{favorites.includes(offer.id) ? "♥" : "♡"}</button>}
              <strong className="mp-card-price">{priceLabel(offer)}</strong>
              <p>
                {offer.description || "Добавьте описание перед публикацией."}
              </p>
              <div className="mp-location">
                {offer.serviceMode === "remote" &&
                offer.template === "service" ? (
                  <Globe size={14} />
                ) : (
                  <MapPin size={14} />
                )}
                <span>{locationLabel(offer) || "Местоположение не указано"}</span>
              </div>
              {mine && <div className="mp-card-bottom">
                  {remove&&<button className="text-button" onClick={()=>{if(window.confirm("Удалить объявление? История переписки и договора сохранится."))void remove(offer.id).catch(()=>{});}}>Удалить</button>}
                  <>
                    <button
                      className="text-button"
                      onClick={() => navigate(`/listing/${offer.id}/edit`)}
                    >
                      <Pencil size={14} />
                      {offer.status === "draft"
                        ? "Продолжить"
                        : "Редактировать"}
                    </button>
                    {offer.status === "published" && (
                      <button
                        className="mp-quiet-action"
                        onClick={() =>
                          save({
                            ...offer,
                            status: "archived",
                            updatedAt: now(),
                          })
                        }
                      >
                        Снять
                      </button>
                    )}
                  </>

              </div>}
            </div>
          </article>
        ))}
      </div>
      {!displayed.length && (
        <Empty
          title={
            mine
              ? "Пока нет объявлений с таким статусом"
              : "Подходящих предложений пока нет"
          }
          text={
            mine
              ? "Выберите другой фильтр или создайте новое объявление."
              : "Измените город, категорию или поисковый запрос."
          }
        >
          <Button
            variant="secondary"
            onClick={() => {
              setStatus("all");
              setCity("all");
              setCategory("all");
              setQuery("");
              setFormat("all");
            }}
          >
            Сбросить фильтры
          </Button>
        </Empty>
      )}
    </>
  );
}

function ListingDetail({
  listing,
  own,
  navigate,
  onContact,
}: {
  listing: Listing;
  own: boolean;
  navigate: MarketplaceProps["navigate"];
  onContact: () => void;
}) {
  const Icon = templateIcons[listing.template];
  return (
    <>
      <button
        className="text-button mp-back"
        onClick={() => navigate(sessionStorage.getItem("catalog-return")||(own ? "/listings/mine" : "/listings/public"))}
      >
        <ArrowLeft size={17} />К объявлениям
      </button>
      {listing.status !== "published" && (
        <Notice tone={listing.status === "draft" ? "green" : "danger"}>
          {listing.status === "draft"
            ? "Это черновик. Его видите только вы. Для публикации заполните ФИО в профиле."
            : "Объявление снято с публикации. Существующие чаты и договоры сохраняются."}
        </Notice>
      )}
      <div className="mp-detail-grid">
          <div className="mp-detail-heading">
            <span>
              <Icon size={18} />
              {categoryNames[listing.template]}
            </span>
            <h1>{listing.title || "Новое объявление"}</h1>
            <p>
              <MapPin size={16} />
              {locationLabel(listing) || "Местоположение не указано"}
            </p>
          </div>
        <div className="mp-detail-main">
          <ListingGallery key={listing.id} listing={listing} />
          <section className="panel mp-description">
            <h2>Описание</h2>
            <p>{listing.description || "Описание ещё не добавлено."}</p>
            <div className="mp-facts">
              <div>
                <span>Категория</span>
                <strong>{categoryNames[listing.template]}</strong>
              </div>
              <div>
                <span>
                  {listing.template === "service"
                    ? "Формат работы"
                    : "Местоположение"}
                </span>
                <strong>
                  {listing.template === "service"
                    ? {
                        local: "На месте",
                        remote: "Удалённо",
                        hybrid: "Удалённо или на месте",
                      }[listing.serviceMode]
                    : locationLabel(listing) || "Не указано"}
                </strong>
              </div>
            </div>
          </section>
        </div>
        <aside className="mp-seller-panel">
          <section className="panel">
            <strong className="mp-detail-price">{priceLabel(listing)}</strong>

            <div className="mp-seller">
              <span className="mp-person">
                <UserRound size={23} />
              </span>
              <div>
                <small>{sellerRoles[listing.template]}</small>
                <h2>{listing.ownerName || "ФИО не заполнено"}</h2>
                <p>Имя указано пользователем</p>
              </div>
            </div>
            {own ? (
              <Button
                className="mp-full"
                onClick={() => navigate(`/listing/${listing.id}/edit`)}
              >
                <Pencil size={17} />
                Редактировать объявление
              </Button>
            ) : (
              <Button
                className="mp-full"
                disabled={listing.status !== "published"}
                onClick={onContact}
              >
                <MessageCircle size={18} />
                {contactLabels[listing.template]}
              </Button>
            )}

          </section>

        </aside>
      </div>
    </>
  );
}

function ListingGallery({listing}: {listing: Listing}) {
  const [photo, setPhoto] = useState(0);
  const [expanded, setExpanded] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const gallery = useRef<HTMLDivElement>(null);
  const count = listing.photos.length;
  const current = Math.min(photo, Math.max(0, count - 1));
  const step = (direction: number) => setPhoto(index => (Math.min(index, count - 1) + direction + count) % count);
  useEffect(() => {
    if (!expanded || !dialog.current) return;
    const modal = dialog.current;
    const overflow = document.body.style.overflow;
    modal.showModal();
    document.body.style.overflow = 'hidden';
    const onKey = (event: KeyboardEvent) => {
      if (count < 2 || !['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
      event.preventDefault();
      setPhoto(index => (Math.min(index, count - 1) + (event.key === 'ArrowLeft' ? -1 : 1) + count) % count);
    };
    modal.addEventListener('keydown', onKey);
    return () => { modal.removeEventListener('keydown', onKey); modal.close(); document.body.style.overflow = overflow; trigger.current?.focus(); };
  }, [expanded, count]);
  useEffect(() => {
    let frame = 0;
    const update = () => {
      frame = 0;
      if (!gallery.current) return;
      const rect = gallery.current.getBoundingClientRect();
      const header = document.querySelector('.app-header')?.getBoundingClientRect();
      const cut = Math.min(rect.height, Math.max(0, (header?.bottom || 0) - rect.top));
      gallery.current.style.setProperty('--gallery-cut', `${cut}px`);
    };
    const schedule = () => { if (!frame) frame = requestAnimationFrame(update); };
    update(); window.addEventListener('scroll', schedule, {passive:true}); window.addEventListener('resize', schedule);
    return () => { cancelAnimationFrame(frame); window.removeEventListener('scroll', schedule); window.removeEventListener('resize', schedule); };
  }, []);
  const arrows = (fullscreen = false) => count > 1 && <>
    <button type="button" className="mp-gallery-arrow mp-gallery-prev" aria-label="Предыдущее фото" onClick={() => step(-1)}><ChevronLeft size={24}/></button>
    <button type="button" className="mp-gallery-arrow mp-gallery-next" aria-label="Следующее фото" onClick={() => step(1)}><ChevronRight size={24}/></button>
    {fullscreen && <span className="mp-gallery-counter" aria-live="polite">{current + 1} / {count}</span>}
  </>;
  return <>
    <div ref={gallery} className="mp-detail-image mp-gallery">
      {listing.photos[current] ? <button ref={trigger} type="button" className="mp-gallery-open" aria-label="Открыть фото на весь экран" onClick={() => setExpanded(true)}><img src={listing.photos[current].src} alt={`${listing.title}, изображение ${current + 1}`}/></button> : <div className="mp-no-photo"><Camera size={40} aria-label="Без фотографии"/></div>}
      {arrows()}
    </div>
    {count > 1 && <div className="mp-thumbs">{listing.photos.map((image, index) => <button type="button" key={image.id} className={current === index ? 'selected' : ''} onClick={() => setPhoto(index)} aria-label={`Изображение ${index + 1}`} aria-pressed={current === index}><img src={image.src} alt=""/></button>)}</div>}
    {expanded && <dialog ref={dialog} className="mp-photo-viewer" aria-label={`Фотографии: ${listing.title}`} onCancel={() => setExpanded(false)} onClose={() => setExpanded(false)} onClick={event => { if (event.target === event.currentTarget) setExpanded(false); }}>
      <button type="button" className="mp-photo-close" aria-label="Закрыть фото" onClick={() => setExpanded(false)} autoFocus><X size={26}/></button>
      <img className="mp-photo-expanded" src={listing.photos[current]?.src} alt={`${listing.title}, изображение ${current + 1}`}/>
      {arrows(true)}
      {count > 1 && <div className="mp-thumbs mp-viewer-thumbs">{listing.photos.map((image, index) => <button type="button" key={image.id} className={current === index ? 'selected' : ''} onClick={() => setPhoto(index)} aria-label={`Изображение ${index + 1}`} aria-pressed={current === index}><img src={image.src} alt=""/></button>)}</div>}
    </dialog>}
  </>;
}

function ListingEditor({
  initial,
  user,
  save,
  navigate,
  openProfile,
}: {
  initial: Listing;
  user: MarketplaceUser;
  save: (listing: Listing) => void | Listing | Promise<Listing>;
  navigate: MarketplaceProps["navigate"];
  openProfile: () => void;
}) {
  const [saved, setSaved] = useState(false);
  const editKey=useRef("listing-edit:"+user.id+":"+(window.location.hash.includes("/listing/new")?"new":initial.id)).current;
  const restore=()=>{try{return JSON.parse(sessionStorage.getItem(editKey)||"null")||initial;}catch{return initial;}};
  const [listing, setListing] = useState<Listing>(restore);
  const [restored]=useState(()=>!!sessionStorage.getItem(editKey));
  useEffect(()=>{if(saved||JSON.stringify(listing)===JSON.stringify(initial))return;try{sessionStorage.setItem(editKey,JSON.stringify(listing));}catch{setImageError("Не удалось сохранить правки в браузере. Сохраните черновик перед уходом.");}},[listing,editKey,saved]);
  const [locationText, setLocationText] = useState([listing.city, listing.location].filter(Boolean).join(", "));
  const [errors, setErrors] = useState<ListingErrors>({});
  const [imageError, setImageError] = useState("");
  const [loading, setLoading] = useState(false);

  const picker = useRef<HTMLInputElement>(null);
  const patch = <K extends keyof Listing>(key: K, value: Listing[K]) => {
    setSaved(false);
    setListing((old) => ({ ...old, [key]: value }));
    setErrors((old) => ({ ...old, [key]: undefined }));
  };
  const addPhotos = async (files: FileList | null) => {
    if (!files?.length) return;
    setImageError("");
    const picked = Array.from(files);
    if (listing.photos.length + picked.length > MAX_PHOTOS) {
      setImageError("Можно добавить не больше 6 изображений.");
      return;
    }
    for (const file of picked) {
      const error = photoError(file);
      if (error) {
        setImageError(`${file.name}: ${error}`);
        return;
      }
    }
    setLoading(true);
    try {
      const photos = await Promise.all(
        picked.map(async (file) => {
          const src = await new Promise<string>((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => resolve(String(reader.result));
            reader.onerror = reject;
            reader.readAsDataURL(file);
          });
          await new Promise<void>((resolve, reject) => {
            const image = new Image();
            image.onload = () => resolve();
            image.onerror = () =>
              reject(new Error("Файл не удалось открыть как изображение."));
            image.src = src;
          });
          return { id: crypto.randomUUID(), src, name: file.name };
        }),
      );
      setListing((old) => ({ ...old, photos: [...old.photos, ...photos] }));
      setErrors((old) => ({ ...old, photo: undefined }));
      setSaved(false);
    } catch (e) {
      setImageError(
        (e as Error).message || "Не удалось прочитать изображение.",
      );
    } finally {
      setLoading(false);
      if (picker.current) picker.current.value = "";
    }
  };
  const saveDraft = async () => {
    const next = {
      ...listing,
      ownerName: user.fullName,
      status: "draft" as const,
      updatedAt: now(),
    };
    try {
      const savedListing = await save(next);
      sessionStorage.removeItem(editKey);setListing(savedListing || next); setSaved(true);
    } catch (error) { setImageError((error as Error).message); }
  };
  const editorForm = useRef<HTMLFormElement>(null);
  const publish = async () => {
    const next = { ...listing, ownerName: user.fullName, updatedAt: now() };
    const found = validatePublication(next, user);
    const first = (["profile", "photo", "title", "description", "amountRub", "city"] as const).find((key) => found[key]);
    setErrors(first ? { [first]: found[first] } : {});
    if (first) {
      if (first === "profile") openProfile();
      else requestAnimationFrame(() => {
        const target = editorForm.current?.querySelector<HTMLElement>(`[data-publication-field="${first}"]`);
        target?.scrollIntoView({ behavior: "smooth", block: "center" });
        target?.focus({ preventScroll: true });
      });
      return;
    }
    setLoading(true);
    try { await save({ ...next, status: "published" }); sessionStorage.removeItem(editKey); navigate("/listings/mine"); }
    catch (error) { setImageError((error as Error).message); }
    finally { setLoading(false); }
  };
  const field = (key: "title" | "description" | "amountRub" | "city") =>
    errors[key] ? (
      <small className="field-error" role="alert">
        {errors[key]}
      </small>
    ) : null;
  return (
    <>
      <button
        className="text-button mp-back"
        onClick={() => navigate("/listings/mine")}
      >
        <ArrowLeft size={17} />
        Мои объявления
      </button>
      <div className="page-heading">
        <div>
          <h1>
            {initial.title ? "Редактирование объявления" : "Новое объявление"}
          </h1>

        </div>
      </div>
      <form
        ref={editorForm}
        className="mp-editor mp-editor-wide"
        onSubmit={(e) => {
          e.preventDefault();
          publish();
        }}
        noValidate
      >
        <div className="mp-editor-main">
          {restored&&<p role="status">Восстановлены несохранённые правки на этом устройстве.</p>}
          {!user.fullName.trim()&&<p>Для публикации нужны фамилия и имя. <button type="button" className="text-button" onClick={openProfile}>Заполнить имя</button></p>}
          <section className="mp-form-section">
            <h2>О предложении</h2>
            <label className="answer-field">
              Категория
              <select
                value={listing.template}
                onChange={(e) => {
                  const template = e.target.value as Template;
                  setListing((old) => ({
                    ...old,
                    template,
                    priceFrom: template === "service",
                    serviceMode: "local",
                  }));
                  setErrors({});
                  setSaved(false);
                }}
              >
                <option value="sale">Продажа</option>
                <option value="rental">Аренда</option>
                <option value="service">Услуги</option>
              </select>
            </label>
            <label className="answer-field">
              Название
              <input
                value={listing.title}
                maxLength={120}
                onChange={(e) => patch("title", e.target.value)}
                placeholder={listing.template === "sale" ? "Например, ноутбук Lenovo IdeaPad 5" : listing.template === "rental" ? "Например, студия у метро Чкаловская" : "Например, разработка сайта для бизнеса"}
                data-publication-field="title"
                aria-invalid={!!errors.title}
              />
              {field("title")}
            </label>
            <label className="answer-field">
              Описание
              <textarea
                rows={5}
                value={listing.description}
                maxLength={8000}
                onChange={(e) => patch("description", e.target.value)}
                placeholder={listing.template === "sale" ? "Состояние, комплектация и особенности товара" : listing.template === "rental" ? "Описание объекта, удобства и условия аренды" : "Что входит в услугу, объём работ и сроки"}
                data-publication-field="description"
                aria-invalid={!!errors.description}
              />
              {field("description")}
            </label>
          </section>
          <section className="mp-form-section">
            <div className="mp-section-title">
              <h2>Изображения</h2>
              <span>Необязательно · до 6</span>
            </div>
            <div className="mp-upload-grid">
              {listing.photos.map((image, i) => (
                <div className="mp-uploaded" key={image.id}>
                  <img
                    src={image.src}
                    alt={`Загруженное изображение ${i + 1}`}
                  />
                  {i === 0 && <span>Обложка</span>}
                  <button
                    type="button"
                    onClick={() =>
                      patch(
                        "photos",
                        listing.photos.filter((p) => p.id !== image.id),
                      )
                    }
                    aria-label={`Удалить изображение ${i + 1}`}
                  >
                    <X size={16} />
                  </button>
                  {i > 0 && (
                    <button
                      className="mp-make-cover"
                      type="button"
                      onClick={() =>
                        patch("photos", [
                          image,
                          ...listing.photos.filter((p) => p.id !== image.id),
                        ])
                      }
                    >
                      На обложку
                    </button>
                  )}
                </div>
              ))}
              {listing.photos.length < MAX_PHOTOS && (
                <label className={`mp-upload ${errors.photo ? "invalid" : ""}`} data-publication-field="photo" tabIndex={0} aria-invalid={!!errors.photo}>
                  <ImagePlus size={28} />
                  <strong>
                    {loading ? "Загружаем…" : "Добавить изображение"}
                  </strong>
                  <span>JPG, PNG, WebP · до 5 МБ</span>
                  <input
                    ref={picker}
                    type="file"
                    accept="image/jpeg,image/png,image/webp"
                    multiple
                    disabled={loading}
                    onChange={(e) => void addPhotos(e.target.files)}
                    aria-label="Добавить изображения"
                  />
                </label>
              )}
            </div>
            {(imageError || errors.photo) && (
              <p className="field-error" role="alert">
                {imageError || errors.photo}
              </p>
            )}
          </section>
          <section className="mp-form-section">
            <h2>Стоимость</h2>
            <div className="mp-two-fields">
              <label className="answer-field">
                {listing.template === "rental" ? "Цена за месяц, ₽" : "Цена, ₽"}
                <input
                  inputMode="decimal"
                  value={listing.amountRub}
                  onChange={(e) => patch("amountRub", e.target.value)}
                  placeholder="45 000"
                  data-publication-field="amountRub"
                aria-invalid={!!errors.amountRub}
                />
                {field("amountRub")}
              </label>
              {listing.template === "service" && (
                <label className="mp-checkbox">
                  <input
                    type="checkbox"
                    checked={listing.priceFrom}
                    onChange={(e) => patch("priceFrom", e.target.checked)}
                  />
                  Стоимость «от»
                </label>
              )}
            </div>
          </section>
          <section className="mp-form-section">
            <h2>
              {listing.template === "service"
                ? "Формат и место работы"
                : "Местоположение"}
            </h2>
            {listing.template === "service" && (
              <label className="answer-field">
                Формат работы
                <select
                  value={listing.serviceMode}
                  onChange={(e) =>
                    patch(
                      "serviceMode",
                      e.target.value as Listing["serviceMode"],
                    )
                  }
                >
                  <option value="local">На месте</option>
                  <option value="remote">Удалённо</option>
                  <option value="hybrid">Удалённо или на месте</option>
                </select>
              </label>
            )}
            {listing.template === "service" &&
            listing.serviceMode === "remote" ? (
              <p className="mp-inline-info">
                <Globe size={18} />
                Удалённую услугу увидят пользователи из любого города.
              </p>
            ) : (
              <>
                <label className="answer-field">
                  Местоположение
                  <input
                    value={locationText}
                    onChange={(e) => {
                      const value = e.target.value;
                      setLocationText(value);
                      const [city, ...address] = value.split(",");
                      setListing((old) => ({ ...old, city: city.trim(), location: address.join(",").trim() }));
                      setErrors((old) => ({ ...old, city: undefined }));
                      setSaved(false);
                    }}
                    data-publication-field="city"
                    aria-invalid={!!errors.city}
                  />
                  {field("city")}
                </label>
              </>
            )}
          </section>
        </div>
        <footer className="mp-editor-actions">
          <section className="mp-publish-panel">
            <Button className="mp-full" type="submit" disabled={loading}>
              {initial.status === "published"
                ? "Сохранить изменения"
                : "Опубликовать"}
            </Button>
            <Button
              className="mp-full"
              type="button"
              variant="secondary"
              disabled={loading}
              onClick={saveDraft}
            >
              Сохранить в черновики
            </Button>
            {saved && (
              <p className="mp-saved" role="status">
                <Check size={16} />
                Черновик сохранён
              </p>
            )}
          </section>
        </footer>
      </form>
    </>
  );
}

function Chats({
  state,
  id,
  navigate,
  update,
  openContract,
  beginContract,
  hideConversation,
}: {
  hideConversation?: (id:string,scope?:"self"|"both")=>Promise<void>;
  state: MarketplaceProps["state"];
  id?: string;
  navigate: MarketplaceProps["navigate"];
  update: (conversation: Conversation) => void;
  openContract: (description: string) => void;
  beginContract?: (conversationId: string) => Promise<void>;
}) {
  const [menu,setMenu]=useState<string|null>(null);
  const [deleting,setDeleting]=useState<string|null>(null);
  const [deleteScope,setDeleteScope]=useState<"self"|"both">("self");
  const [deleteBusy,setDeleteBusy]=useState(false);
  const [deleteError,setDeleteError]=useState("");
  useEffect(()=>{
    const close=(e:PointerEvent)=>{if(!(e.target as Element).closest(".mp-chat-menu"))setMenu(null);};
    const escape=(e:KeyboardEvent)=>{if(e.key==="Escape")setMenu(null);};
    document.addEventListener("pointerdown",close);document.addEventListener("keydown",escape);
    return()=>{document.removeEventListener("pointerdown",close);document.removeEventListener("keydown",escape);};
  },[]);
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");
  const conversation = state.conversations.find((c) => c.id === id);
  const visible = state.conversations.filter(
    (c) =>
      (filter === "all" ||
        (filter === "unread" && c.unread > 0) ||
        (filter === "contract" && c.contract)) &&
      `${c.peerName} ${c.title}`.toLowerCase().includes(search.toLowerCase()),
  );
  // Read only the opened thread; never mark other conversations read when changing filters.
  useEffect(() => {
    const markVisibleRead = () => {
      if (document.visibilityState === "visible" && conversation?.unread)
        update({ ...conversation, unread: 0 });
    };
    markVisibleRead();
    document.addEventListener("visibilitychange", markVisibleRead);
    window.addEventListener("focus", markVisibleRead);
    return () => {
      document.removeEventListener("visibilitychange", markVisibleRead);
      window.removeEventListener("focus", markVisibleRead);
    };
  }, [id, conversation?.unread, conversation?.messages.at(-1)?.id]);
  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Чаты</h1>

        </div>
      </div>
      <div className={`mp-chat-grid ${conversation ? "has-thread" : ""}`}>
        <aside className="mp-inbox panel">
          <div className="mp-inbox-heading">
            <h2>Сообщения</h2>
            <select className="mp-chat-filter" aria-label="Фильтр чатов" value={filter} onChange={e=>setFilter(e.target.value)}><option value="all">Все</option><option value="unread">Непрочитанные</option><option value="contract">С договорами</option></select>
          </div>
          <label className="mp-search">
            <Search size={17} />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Имя или предмет сделки"
              aria-label="Поиск чатов"
            />
          </label>
          <div className="mp-chat-list">
            {visible.map((c) => (
              <div className="mp-chat-entry" key={c.id}>
              <button
                className={`mp-chat-row ${c.id === id ? "selected" : ""}`}
                onClick={() => navigate(`/chats/${c.id}`)}
              >
                <span className="mp-person">{initials(c.peerName)}</span>
                <span className="mp-chat-row-body">
                  <strong>{shortName(c.peerName)}</strong>
                  <b>{c.title}</b>
                  <span>{chatPreview(c.messages.at(-1)?.text || "Начните переписку")}</span>
                  <small>
                    {c.contract ? (
                      <>
                        <FileText size={14} /><span>№{contractNumber(c.contract.id)} · {contractStatus(c.contract.status)}</span>
                      </>
                    ) : c.listingId ? (
                      "По объявлению"
                    ) : (
                      "Личный диалог"
                    )}
                  </small>
                </span>
                {c.unread > 0 && <span className="mp-count">{c.unread}</span>}
              </button>
              {hideConversation&&<div className="mp-chat-menu">
                <button className="icon-button mp-chat-menu-toggle" aria-label={`Действия чата с ${shortName(c.peerName)}`} aria-expanded={menu===c.id} aria-haspopup="menu" onClick={()=>setMenu(menu===c.id?null:c.id)}><MoreHorizontal size={20}/></button>
                {menu===c.id&&<div className="mp-chat-menu-popup" role="menu"><button role="menuitem" onClick={()=>{setDeleting(c.id);setDeleteScope("self");setDeleteError("");setMenu(null);}}>Удалить чат</button></div>}
              </div>}
              </div>
            ))}
            {!!state.conversations.length && !visible.length && (
              <p className="mp-inbox-empty">Нет подходящих диалогов</p>
            )}
          </div>
          <p className="mp-inbox-note">
            <ShieldCheck size={14} />
            Личный AI-диалог не попадает в переписку с человеком.
          </p>
        </aside>
        <div className="mp-thread-shell">
          {conversation ? (
            <ConversationPanel
              key={conversation.id}
              conversation={conversation}
              state={state}
              navigate={navigate}
              update={update}
              openContract={openContract}
              beginContract={beginContract}
            />
          ) : (
            <div className="panel mp-select-chat">
              <MessageCircle size={35} />
              <h2>{state.conversations.length?"Выберите переписку":"У вас пока нет чатов"}</h2>
              {state.conversations.length>0&&<p>Чаты по объявлениям и существующим договорам собраны слева.</p>}
              <Button
                variant="secondary"
                onClick={() => navigate("/listings/public")}
              >
                Найти объявление
              </Button>
            </div>
          )}
        </div>
      </div>
      <Dialog open={!!deleting} onClose={()=>{if(!deleteBusy)setDeleting(null);}} title="Удалить чат?">
        <p>Договор и история его исполнения сохранятся.</p>
        <fieldset className="mp-delete-options" disabled={deleteBusy}>
          <label><input type="radio" name="chat-delete-scope" value="self" checked={deleteScope==="self"} onChange={()=>setDeleteScope("self")}/><span><strong>Только у меня</strong><small>У собеседника переписка останется.</small></span></label>
          <label><input type="radio" name="chat-delete-scope" value="both" checked={deleteScope==="both"} onChange={()=>setDeleteScope("both")}/><span><strong>У обоих</strong><small>Переписка исчезнет из чатов обоих участников.</small></span></label>
        </fieldset>
        {deleteError&&<p className="field-error" role="alert">{deleteError}</p>}
        <div className="dialog-actions"><Button variant="secondary" disabled={deleteBusy} onClick={()=>setDeleting(null)}>Отмена</Button><Button busy={deleteBusy} onClick={async()=>{if(!deleting||!hideConversation)return;setDeleteBusy(true);setDeleteError("");try{await hideConversation(deleting,deleteScope);setDeleting(null);}catch(e){setDeleteError((e as Error).message);}finally{setDeleteBusy(false);}}}>Удалить</Button></div>
      </Dialog>
    </>
  );
}

function ConversationPanel({
  conversation,
  state,
  navigate,
  update,
  openContract,
  beginContract,
  hideConversation,
}: {
  hideConversation?: (id:string,scope?:"self"|"both")=>Promise<void>;
  conversation: Conversation;
  state: MarketplaceProps["state"];
  navigate: MarketplaceProps["navigate"];
  update: (conversation: Conversation) => void;
  openContract: (description: string) => void;
  beginContract?: (conversationId: string) => Promise<void>;
}) {
  const [showContext,setShowContext]=useState(false);
  const composerInput = useRef<HTMLTextAreaElement>(null);
  useEffect(()=>{if(window.matchMedia("(min-width:761px)").matches)composerInput.current?.focus({preventScroll:true});},[conversation.id]);
  const [reply, setReply] = useState("");
  const [messageError, setMessageError] = useState("");
  const thread = useRef<HTMLDivElement>(null);
  const listing = state.listings.find((l) => l.id === conversation.listingId);
  useEffect(() => {
    if (thread.current) thread.current.scrollTop = thread.current.scrollHeight;
  }, [conversation.messages.length]);
  const begin = () => {
    if (beginContract) { void beginContract(conversation.id); return; }
    const prepared = prepareChatContract(conversation, listing);
    if (prepared !== conversation) update(prepared);
    navigate(`/compose/${conversation.id}`);
  };
  return (
    <section className="mp-conversation panel">
      <div className="mp-thread-header mp-peer-header">
        <button
          className="icon-button mp-mobile-back"
          onClick={() => navigate("/chats")}
          aria-label="К списку чатов"
        >
          <ArrowLeft size={20} />
        </button>
        <span className="mp-person">
          <UserRound size={22} />
        </span>
        <div className="mp-peer-identity">
          <h2>{conversation.peerName}</h2>
          <p>{conversation.title}</p>
        </div>
        <Button className="mp-header-contract" onClick={begin}>
          <FileText size={17} />
          Предложить договор
        </Button>
      </div>
      <div className="mp-context-controls"><button className="text-button" onClick={()=>setShowContext(!showContext)}>{showContext?"Скрыть сведения":"Объявление и договор"}</button></div>
      {showContext && listing && (
        <button
          className="mp-chat-context"
          onClick={() => navigate(`/listing/${listing.id}`)}
        >
          <ListingImage listing={listing} />
          <span>
            <strong>{listing.title}</strong>
            <small>
              {priceLabel(listing)} ·{" "}
              {listing.status === "published"
                ? locationLabel(listing)
                : "Объявление снято"}
            </small>
          </span>
          <ArrowUpRight size={17} />
        </button>
      )}
      {showContext && conversation.contract && (
        <button
          className="mp-linked-contract"
          onClick={() =>
            openContract(
              `Договор №${conversation.contract!.id} · ${conversation.contract!.status}`,
            )
          }
        >
          <span className="mp-linked-icon"><FileText size={20} /></span>
          <span className="mp-linked-details">
            <strong title={`Договор №${conversation.contract.id}`}>Договор №{contractNumber(conversation.contract.id)}</strong>
            <span>{conversation.contract.title}</span>
          </span>
          <span className="mp-linked-status">{contractStatus(conversation.contract.status)}</span>
          <ArrowUpRight size={16} />
        </button>
      )}
      <div
        ref={thread}
        className="mp-peer-thread"
        role="log"
        aria-label="Переписка с пользователем"
        aria-live="polite"
      >
        {!conversation.messages.length && (
          <div className="mp-first-message">
            <MessageCircle size={28} />
            <h3>Начните с вопроса</h3>
            <p>Уточните состояние, стоимость или удобное время встречи.</p>
          </div>
        )}
        {conversation.messages.map((message) =>
          message.kind === "contract" ? (
            <div
              className={message.contractSenderId
                ? `mp-contract-event ${message.contractSenderId === state.user.id ? "mp-contract-event--outgoing" : "mp-contract-event--incoming"}`
                : "mp-contract-event"}
              key={message.id}
            >
              <FileText size={22} />
              <div>
                <strong>{chatPreview(message.text)}</strong>
                <button
                  className="text-button"
                  onClick={() => openContract(message.text)}
                >
                  Открыть договор
                  <ArrowUpRight size={14} />
                </button>
              </div>
            </div>
          ) : (
            <div
              className={`mp-message ${message.senderId === state.user.id ? "self" : "peer"}`}
              key={message.id}
            >
              <small>
                {message.senderId === state.user.id
                  ? "Вы"
                  : shortName(conversation.peerName)}
              </small>
              <p>{message.text}</p>
              <time>{time(message.createdAt)}</time>
            </div>
          ),
        )}

      </div>
      <form
        className="mp-peer-composer"
        onSubmit={(event) => {
          event.preventDefault();
          try {
            update(appendPeerMessage(conversation, state.user.id, reply));
            setReply("");
            setMessageError("");
          } catch (error) {
            setMessageError((error as Error).message);
          }
        }}
      >
        <label className="sr-only" htmlFor="peer-message">
          Сообщение собеседнику
        </label>
        <textarea
          ref={composerInput}
          id="peer-message"
          rows={2}
          value={reply}
          maxLength={8000}
          onChange={(event) => setReply(event.target.value)}
          placeholder="Напишите собеседнику…"
          onKeyDown={(event) => {
            if (
              event.key === "Enter" &&
              !event.shiftKey &&
              !event.nativeEvent.isComposing
            ) {
              event.preventDefault();
              if (reply.trim()) event.currentTarget.form?.requestSubmit();
            }
          }}
        />
        <Button type="submit" aria-label="Отправить сообщение" disabled={!reply.trim()}>
          <Send size={18} />
        </Button>
      </form>
      {messageError && (
        <p className="field-error" role="alert">
          {messageError}
        </p>
      )}
    </section>
  );
}

function ContractComposer({
  conversation,
  state,
  navigate,
  update,
  createDraft,
}: {
  conversation?: Conversation;
  state: MarketplaceProps["state"];
  navigate: MarketplaceProps["navigate"];
  update: (conversation: Conversation) => void;
  createDraft: MarketplaceProps["onCreateDraft"];
}) {
  const [sources, setSources] = useState(false);
  const initialized = useRef(false);
  useEffect(() => {
    if (conversation && !conversation.draft && !initialized.current) {
      initialized.current = true;
      update(
        prepareChatContract(
          conversation,
          state.listings.find((l) => l.id === conversation.listingId),
        ),
      );
    }
  }, [conversation?.id, conversation?.draft]);
  if (!conversation)
    return (
      <Empty
        title="Переписка не найдена"
        text="Выберите собеседника и нажмите «Предложить договор» в шапке чата."
      >
        <Button onClick={() => navigate("/chats")}>К чатам</Button>
      </Empty>
    );
  return (
    <div className="mp-contract-page">
      <button
        className="text-button mp-back"
        onClick={() => navigate(`/chats/${conversation.id}`)}
      >
        <ArrowLeft size={17} />
        Вернуться к переписке
      </button>
      <div className="page-heading">
        <div>
          <h1>Составление договора</h1>
          <p>
            Собеседник и известные условия уже перенесены. Уточните оставшееся с
            помощником.
          </p>
        </div>
      </div>
      <div className="mp-contract-context">
        <span className="mp-person">
          <UserRound size={21} />
        </span>
        <div>
          <small>Договор с контрагентом</small>
          <strong>{conversation.peerName}</strong>
        </div>
        <div className="mp-contract-subject">
          <small>Из переписки</small>
          <strong>{conversation.title}</strong>
        </div>
        <button className="text-button" onClick={() => setSources(true)}>
          <MessageCircle size={16} />
          Посмотреть переписку
          <ArrowUpRight size={14} />
        </button>
      </div>
      <section className="panel mp-contract-builder">
        <div className="mp-builder-heading">
          <span className="mp-person agent">
            <Sparkles size={22} />
          </span>
          <div>
            <h2>Помощник по договору</h2>
            <p>Уточняет недостающие условия · сообщения видите только вы</p>
          </div>
        </div>
        {conversation.draft ? (
          <AssistantWorkspace
            conversation={conversation}
            update={update}
            createDraft={createDraft}
            onSource={() => setSources(true)}
          />
        ) : (
          <div className="mp-empty" role="status">
            Переносим условия из переписки…
          </div>
        )}
      </section>
      <Dialog
        open={sources}
        onClose={() => setSources(false)}
        title="Переписка — источник условий"
      >
        <p className="mp-dialog-copy">
          Здесь можно проверить договорённости. Чтобы ответить собеседнику,
          вернитесь к переписке.
        </p>
        <div className="mp-source-log">
          {conversation.messages
            .filter((message) => message.kind === "text")
            .map((message) => (
              <div className="mp-source-item" key={message.id}>
                <strong>
                  {message.senderId === state.user.id
                    ? "Вы"
                    : shortName(conversation.peerName)}{" "}
                  · {time(message.createdAt)}
                </strong>
                <p>{message.text}</p>
              </div>
            ))}
        </div>
        <div className="dialog-actions">
          <Button onClick={() => setSources(false)}>
            Продолжить составление
          </Button>
        </div>
      </Dialog>
    </div>
  );
}

function AssistantWorkspace({
  conversation,
  update,
  createDraft,
  onSource,
}: {
  conversation: Conversation;
  update: (conversation: Conversation) => void;
  createDraft: MarketplaceProps["onCreateDraft"];
  onSource: () => void;
}) {
  const draft = conversation.draft!;
  const [reply, setReply] = useState("");
  const [submitError, setSubmitError] = useState("");
  const logEnd = useRef<HTMLDivElement>(null);
  useEffect(() => {
    logEnd.current?.scrollIntoView({ block: "nearest" });
  }, [conversation.assistantMessages.length]);
  const fields = draftFields[draft.template];
  const errors = draftFieldErrors(draft.template, draft.fields);
  const complete = fields.length - Object.keys(errors).length;
  const sourcesChanged =
    draft.sourceMessageCount > 0 &&
    conversation.messages.filter((m) => m.kind === "text").length !==
      draft.sourceMessageCount;
  const patchField = (key: string, value: string) =>
    update({
      ...conversation,
      draft: {
        ...draft,
        fields: { ...draft.fields, [key]: value },
        confirmed: false,
        saved: false,
      },
    });
  return (
    <div className="mp-ai-workspace">
      <div className="mp-ai-dialog">
        <div
          className="mp-ai-log"
          role="log"
          aria-label="Личный диалог с AI-помощником"
          aria-live="polite"
        >
          {conversation.assistantMessages.map((message) => (
            <div className={`mp-ai-message ${message.role}`} key={message.id}>
              <span className="mp-ai-message-icon">
                {message.role === "assistant" ? (
                  <Bot size={18} />
                ) : (
                  <UserRound size={17} />
                )}
              </span>
              <div>
                <small>
                  {message.role === "assistant"
                    ? "Демо-помощник · только для вас"
                    : "Вы → помощнику"}
                </small>
                <p>{message.text}</p>
              </div>
            </div>
          ))}
          <div ref={logEnd} />
          {sourcesChanged && (
            <Notice tone="danger">
              В переписке появились новые сообщения. Проверьте источник перед
              подготовкой договора; поля не перезаписывались.
            </Notice>
          )}
          {draft.saved && (
            <div className="mp-draft-saved">
              <FileText size={23} />
              <h3>Личный черновик подготовлен</h3>
              <p>
                Далее — действующая генерация, проверка и просмотр договора.
                Подписание и отправка собеседнику выполняются отдельно.
              </p>
              <strong>Получатель: {conversation.peerName}</strong>
            </div>
          )}
        </div>
        <form
          className="mp-ai-composer"
          onSubmit={(e) => {
            e.preventDefault();
            if (!reply.trim()) return;
            update(answerContractQuestion(conversation, reply));
            setReply("");
          }}
        >
          <label htmlFor="assistant-message">Уточнение для AI-помощника</label>
          <div>
            <textarea
              id="assistant-message"
              rows={2}
              maxLength={8000}
              value={reply}
              onChange={(e) => setReply(e.target.value)}
              placeholder="Ответьте на вопрос помощника…"
            />
            <Button type="submit" aria-label="Отправить сообщение" disabled={!reply.trim()}>
              <Send size={18} />
              Помощнику
            </Button>
          </div>
        </form>
      </div>
      <aside className="mp-draft-fields">
        <div className="mp-draft-fields-title">
          <h2>Условия договора</h2>
          <span>
            {complete} / {fields.length}
          </span>
        </div>
        <p className="mp-counterparty">
          <UserRound size={16} />
          Контрагент: <strong>{conversation.peerName}</strong>
        </p>
        <button className="text-button mp-source-button" onClick={onSource}>
          <FileText size={15} />
          Проверить переписку-источник
        </button>
        <div className="mp-draft-form">
          {fields.map((field) => (
            <label className="answer-field" key={field.key}>
              <span>{field.label}</span>
              {field.type === "textarea" ? (
                <textarea
                  rows={3}
                  aria-label={field.label}
                  aria-describedby={"mp-help-" + field.key}
                  value={draft.fields[field.key] || ""}
                  onChange={(e) => patchField(field.key, e.target.value)}
                />
              ) : (
                <input
                  aria-label={field.label}
                  aria-describedby={"mp-help-" + field.key}
                  type={field.type || "text"}
                  value={draft.fields[field.key] || ""}
                  min={field.min}
                  max={field.max}
                  step={
                    field.type === "number"
                      ? field.key.endsWith("_rub")
                        ? "0.01"
                        : "1"
                      : undefined
                  }
                  onChange={(e) => patchField(field.key, e.target.value)}
                />
              )}
              <small
                id={"mp-help-" + field.key}
                className={
                  errors[field.key] ? "mp-needs-answer" : "mp-field-help"
                }
              >
                {errors[field.key] ||
                  field.help ||
                  (field.key === "amount_rub" &&
                  draft.sourceMessageIds.includes("m4") &&
                  draft.fields[field.key] === "45000"
                    ? "Из демонстрационной переписки. Проверьте сумму."
                    : "")}
              </small>
            </label>
          ))}
        </div>
        <p className="mp-timezone-note">
          Даты в макете — Екатеринбург (UTC+5). На сервер передаются после
          нормализации в зону договора.
        </p>
        <label className="mp-checkbox">
          <input
            type="checkbox"
            checked={draft.confirmed}
            disabled={Object.keys(errors).length > 0}
            onChange={(e) =>
              update({
                ...conversation,
                draft: { ...draft, confirmed: e.target.checked },
              })
            }
          />
          <span>Я проверил условия и контрагента</span>
        </label>
        <Button
          className="mp-full"
          disabled={
            !draft.confirmed || Object.keys(errors).length > 0 || draft.saved
          }
          onClick={() => {
            try {
              createDraft(conversation.id, { ...draft, saved: true });
              setSubmitError("");
            } catch (error) {
              setSubmitError((error as Error).message);
            }
          }}
        >
          <FileText size={17} />
          {draft.saved ? "Черновик подготовлен" : "Подготовить черновик"}
        </Button>
        {submitError && (
          <p className="field-error" role="alert">
            {submitError}
          </p>
        )}
        <p className="mp-private-help">
          Ничего не отправляется человеку. Генерация, проверка и подписи —
          следующий этап.
        </p>
      </aside>
    </div>
  );
}
