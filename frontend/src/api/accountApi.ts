import { api } from './api';
import type {
  ResetPasswordRequest,
  ModifyEmailRequest,
  ModifyPasswordRequest,
  InviteListResponse,
  InviteCodeItem,
  InviteQuotaInfo,
} from '../types/index';


export const accountApi = {
  // Get verification code
  getCode: async (data: { mode: string; email: string }) => {
    const response = await api.post('/api/accounts/getCode', data);
    return response.data;
  },

  // Reset password (uses same-origin /api proxy in production so Cloudflare WAF 403 is directly readable)
  resetPassword: async (data: ResetPasswordRequest) => {
    const cfg = import.meta.env.DEV ? undefined : { baseURL: '' };
    const response = await api.put('/api/accounts/resetPW', data, cfg);
    return response.data;
  },

  // Modify email
  modifyMail: async (data: ModifyEmailRequest) => {
    const response = await api.put('/api/accounts/modifyMail', data);
    return response.data;
  },

  // Modify password
  modifyPW: async (data: ModifyPasswordRequest) => {
    const response = await api.put('/api/accounts/modifyPW', data);
    return response.data;
  },

  // Invite codes
  listInvites: async (): Promise<InviteListResponse> => {
    const response = await api.get('/api/accounts/invites');
    return response.data;
  },

  createInvite: async (): Promise<{ invite: InviteCodeItem; quota: InviteQuotaInfo }> => {
    const response = await api.post('/api/accounts/invites');
    return response.data;
  },

  revokeInvite: async (id: number): Promise<{ invite: InviteCodeItem; quota: InviteQuotaInfo }> => {
    const response = await api.delete(`/api/accounts/invites/${id}`);
    return response.data;
  },
};
