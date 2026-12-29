import { request } from '../../../api/client'
import { type PaymentHistoryResponse, yearQuery } from '../../payment/api/payment'
import type {
  CompositeProfile,
  LedgerCheckoutResponse,
  OnlinePayment,
  SelfPayQuote,
  Student,
} from '../../student/api/student'

export const parentApi = {
  children: () => request<Student[]>('/parents/me/children/'),

  child: (id: string) => request<CompositeProfile>(`/parents/me/children/${id}/`),

  // GET /parents/me/children/{id}/payments/ — object-level authorisation
  // via _own_children_queryset server-side (a parent can't reach another
  // parent's child by changing this id), same as child() above.
  childPayments: (id: string, year?: number) =>
    request<PaymentHistoryResponse>(`/parents/me/children/${id}/payments/${yearQuery(year)}`),

  // Paying a child's monthly fee online — the same flow as a student's own
  // Pay online, for one of this parent's children. Amount decided server-side.
  payOnlineQuote: (id: string) =>
    request<SelfPayQuote>(`/parents/me/children/${id}/payments/pay-online/`),
  payOnlineStart: (id: string, months: string[]) =>
    request<LedgerCheckoutResponse>(`/parents/me/children/${id}/payments/pay-online/`, {
      method: 'POST',
      body: JSON.stringify({ months }),
    }),
  payOnlineConfirm: (id: string, attemptId: string, payload: Record<string, string>) =>
    request<OnlinePayment>(
      `/parents/me/children/${id}/payments/pay-online/${attemptId}/confirm/`,
      { method: 'POST', body: JSON.stringify({ payload }) },
    ),

  settings: () =>
    request<{
      is_portal_enabled: boolean
      preferred_language: string
      sms_opt_in: boolean
      whatsapp_opt_in: boolean
      email_opt_in: boolean
      push_opt_in: boolean
    }>('/parents/me/settings/'),

  updateSettings: (
    body: Partial<{
      preferred_language: string
      sms_opt_in: boolean
      whatsapp_opt_in: boolean
      email_opt_in: boolean
      push_opt_in: boolean
    }>,
  ) => request('/parents/me/settings/', { method: 'PATCH', body: JSON.stringify(body) }),
}
