import type { Deal } from './types';

export function pageFor(deal: Deal) {
 if (deal.server?.simulation_id || ['active', 'disputed', 'completed', 'cancelled', 'defaulted'].includes(deal.status)) return 'emulator';
 if (['awaiting_approval', 'ready'].includes(deal.status)) return 'waiting';
 if (['interviewing', 'draft'].includes(deal.status)) return 'interview';
 return 'contract';
}

export function executionRedirect(deal: Deal, page: string) {
 return !!deal.server?.simulation_id && ['waiting', 'party', 'contract'].includes(page);
}
