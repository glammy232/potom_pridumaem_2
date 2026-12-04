import type { FinanceOverview } from './finance';
import rental from '../../../shared/examples/rental.contract.json';

/** Temporary types for the proposed contracts.md v0.1. Replace with generated OpenAPI types. */
export type Template = 'rental' | 'sale' | 'service';
export type Role = 'payer' | 'payee';
export type Scenario = 'success' | 'late' | 'dispute';
export type Contract = typeof rental;
export type Status = 'draft' | 'interviewing' | 'generating' | 'rejected' | 'verified' | 'awaiting_approval' | 'ready' | 'active' | 'disputed' | 'completed' | 'cancelled' | 'defaulted';
export interface Message { role: 'user' | 'assistant'; content: string }
export interface Issue { issue_id: string; severity: 'warning' | 'blocking'; message: string; resolution: string | null; status: 'open' | 'resolved' }
export interface Approval { full_name?:string; party_id: string; version: number; dsl_sha256: string; approved_at: string }
export interface Verification { valid: boolean; contract_id: string; version: number; dsl_sha256: string; errors: { code: string; path: string; message: string }[]; warnings: { code: string; path: string; message: string }[] }
export interface Deal {
  deal_id: string; session_id: string; title: string; template: Template; status: Status; version: number;
  server?: Record<string, any>; creator_login?: string; sender_login?: string; recipient_login?: string;
  description: string; amount_minor: number; updated_at: string; messages: Message[]; interview_step: number;
  contract: Contract | null; verification: Verification | null; issues: Issue[]; approvals: Approval[];
  scenario: Scenario; simulation_step: number;
}
export interface Operation { id: string; date: string; type: 'freeze' | 'release' | 'refund' | 'penalty' | 'top_up'; label: string; amount_minor: number; from: string; to: string; reason: string }
export interface TimelineEvent { label: string; date: string; detail: string; tone?: 'warning' | 'danger' }
export interface Snapshot {
  status: Status; title: string; note: string; date: string; payer: number; payee: number; escrow: number; total: number;
  events: TimelineEvent[]; operations: Operation[]; next_label: string | null;
}
export interface PaymentApi {
  finance(login: string): Promise<FinanceOverview>;
  listDeals(): Promise<Deal[]>;
  getDeal(id: string): Promise<Deal>;
  createDeal(template: Template, description: string, creatorLogin?: string, creatorRole?: Role, title?: string): Promise<Deal>;
  message(id: string, text: string): Promise<Deal>;
  answerFields(id: string, answers: { index: number; text: string }[], expectedVersion: number): Promise<Deal>;
  generate(id: string, expectedVersion: number, recipientLogin?: string, confirmation?: {amounts:Record<string,number>;accept_escrow:boolean;property_address?:string}): Promise<Deal>;
  sendDeal(id: string, senderLogin: string, recipientLogin: string, expectedVersion: number): Promise<Deal>;
  approve(id: string, role: Role, version: number, actorLogin?: string): Promise<Deal>;
  revise(id: string): Promise<Deal>;
  start(id: string, scenario: Scenario): Promise<Deal>;
  step(id: string): Promise<Deal>;
  snapshot(deal: Deal): Promise<Snapshot>;
}
