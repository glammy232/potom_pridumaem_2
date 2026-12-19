import type { Template } from "../../api/types";

export type ListingStatus = "draft" | "published" | "archived";
export type ServiceMode = "local" | "remote" | "hybrid";
export interface MarketplaceUser {
  id: string;
  login: string;
  fullName: string;
}
export interface ListingPhoto {
  id: string;
  src: string;
  name: string;
}
export interface Listing {
  id: string;
  revision?: number;
  ownerId: string;
  ownerName: string;
  template: Template;
  title: string;
  description: string;
  amountRub: string;
  priceFrom: boolean;
  city: string;
  location: string;
  serviceMode: ServiceMode;
  status: ListingStatus;
  photos: ListingPhoto[];
  updatedAt: string;
}
export interface PeerMessage {
  id: string;
  senderId: string | null;
  contractSenderId?: string;
  kind: "text" | "contract";
  text: string;
  createdAt: string;
  contractId?: string;
}
export interface AssistantMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
}
export interface Conversation {
  id: string;
  listingId: string | null;
  peerId: string;
  peerName: string;
  title: string;
  unread: number;
  messages: PeerMessage[];
  assistantMessages: AssistantMessage[];
  contract?: { id: string; title: string; status: string };
  draft?: ContractDraft;
}
export interface ContractDraft {
  id: string;
  template: Template;
  fields: Record<string, string>;
  confirmed: boolean;
  sourceMessageIds: string[];
  sourceMessageCount: number;
  saved: boolean;
}
export interface MarketplaceState {
  schemaVersion: 2;
  user: MarketplaceUser;
  listings: Listing[];
  conversations: Conversation[];
}
export type ListingErrors = Partial<
  Record<
    "photo" | "profile" | "title" | "description" | "amountRub" | "city",
    string
  >
>;
export interface DraftField {
  key: string;
  label: string;
  type?: "text" | "number" | "datetime-local" | "textarea";
  help?: string;
  min?: number;
  max?: number;
}

/** Controlled UI boundary. A production adapter must enforce authorization and validation on the server. */
export interface MarketplaceLiveActions {
  deleteListing(id:string):Promise<void>;
  hideConversation(id:string,scope?:"self"|"both"):Promise<void>;
  saveListing: (listing: Listing) => Promise<Listing>;
  contact: (listing: Listing) => Promise<string>;
  begin: (conversationId: string) => Promise<void>;
  openContract: (description: string) => void;
}
export interface MarketplaceProps {
  live?: MarketplaceLiveActions;
  state: MarketplaceState;
  route: string;
  navigate: (route: string) => void;
  onChange: (next: MarketplaceState) => void;
  onCreateDraft: (conversationId: string, draft: ContractDraft) => void;
}
