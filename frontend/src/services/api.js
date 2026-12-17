import axios from 'axios';

export const API_BASE =
  import.meta.env.VITE_API_URL || (import.meta.env.PROD ? '/qr-api' : '');

const BASE_PATH = (import.meta.env.BASE_URL || '/qr/').replace(/\/+$/, '');
const LOGIN_PATH = `${BASE_PATH}/login`;

const api = axios.create({
  baseURL: API_BASE,
  headers: {
    'Content-Type': 'application/json',
  },
});

// Attach JWT token to every request
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// Handle 401 responses
api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      localStorage.removeItem('token');
      localStorage.removeItem('user');
      if (window.location.pathname !== LOGIN_PATH) {
        window.location.href = LOGIN_PATH;
      }
    }
    return Promise.reject(error);
  }
);

// Auth
export const authAPI = {
  login: (username, password) => api.post('/api/auth/login', { username, password }),
  logout: () => api.post('/api/auth/logout'),
  me: () => api.get('/api/auth/me'),
  changePassword: (current_password, new_password) =>
    api.post('/api/auth/change-password', { current_password, new_password }),
  createUser: (data) => api.post('/api/auth/users', data),
  listUsers: () => api.get('/api/auth/users'),
  updateUser: (id, data) => api.put(`/api/auth/users/${id}`, data),
  resetPassword: (id, new_password) =>
    api.post(`/api/auth/users/${id}/reset-password`, { new_password }),
  deleteUser: (id) => api.delete(`/api/auth/users/${id}`),
  requestAdminRecovery: () =>
    api.post('/api/auth/admin/recovery/request', {}, { headers: { 'Cache-Control': 'no-store' } }),
  resetAdminRecovery: (challenge_id, otp, new_password) =>
    api.post(
      '/api/auth/admin/recovery/reset',
      { challenge_id, otp, new_password },
      { headers: { 'Cache-Control': 'no-store' } }
    ),
};

// QR Codes
export const qrAPI = {
  bulkGenerate: (quantity) => api.post('/api/qr/bulk-generate', { quantity }),
  list: (params) => api.get('/api/qr', { params }),
  get: (id) => api.get(`/api/qr/${id}`),
  getHistory: (id) => api.get(`/api/qr/${id}/history`),
  assign: (id, data) => api.post(`/api/qr/${id}/assign`, data),
  bulkAssign: (data) => api.post('/api/qr/bulk-assign', data),
  reassign: (id, data) => api.post(`/api/qr/${id}/reassign`, data),
  deactivate: (id) => api.post(`/api/qr/${id}/deactivate`),
  reactivate: (id) => api.post(`/api/qr/${id}/reactivate`),
  retire: (id) => api.post(`/api/qr/${id}/retire`),
  recover: (id) => api.post(`/api/qr/${id}/recover`),
  resolve: (token) => api.get(`/api/qr/resolve/${token}`),
  getStats: () => api.get('/api/qr/stats'),
  getBusinesses: () => api.get('/api/qr/businesses'),
  getAnalytics: (id, days = 30) => api.get(`/api/qr/${id}/analytics`, { params: { days } }),
  exportCSV: (params) => api.get('/api/qr/export/csv', { params, responseType: 'blob' }),
};

// Printing
export const printAPI = {
  exportPDF: (data) => api.post('/api/qr/export/pdf', data, { responseType: 'blob' }),
  exportPNG: (qrId, size = 300) => api.get(`/api/qr/export/png/${qrId}?size=${size}`, { responseType: 'blob' }),
  exportZIP: (data) => api.post('/api/qr/export/zip', data, { responseType: 'blob' }),
  exportStudioPDF: (data) => api.post('/api/qr/export/studio-pdf', data, { responseType: 'blob' }),
  previewStudioSheet: (data) => api.post('/api/qr/export/studio-preview', data),
};

// Analytics
export const analyticsAPI = {
  overview: (params) => api.get('/api/analytics/overview', { params }),
  trends: (days = 30) => api.get('/api/analytics/trends', { params: { days } }),
  scans: (params) => api.get('/api/analytics/scans', { params }),
};

// Admin, Backups & Audit
export const adminAPI = {
  createBackup: () => api.post('/api/admin/backups'),
  getBackups: () => api.get('/api/admin/backups'),
  downloadBackup: (filename) =>
    api.get(`/api/admin/backups/${filename}/download`, { responseType: 'blob' }),
  getAuditLogs: (params) => api.get('/api/admin/audit-logs', { params }),
  cleanupTestData: () => api.post('/api/admin/inventory/cleanup-test-data'),
};

// Client-Wise QR Usage & Activation Management
export const clientAPI = {
  getOverview: () => api.get('/api/clients/overview'),
  list: (params) => api.get('/api/clients', { params }),
  getDetail: (clientName, params) =>
    api.get(`/api/clients/${encodeURIComponent(clientName)}`, { params }),
  getAnalytics: (clientName, days = 30) =>
    api.get(`/api/clients/${encodeURIComponent(clientName)}/analytics?days=${days}`),
  activateQR: (clientName, qrId) =>
    api.post(`/api/clients/${encodeURIComponent(clientName)}/qr/${qrId}/activate`),
  deactivateQR: (clientName, qrId) =>
    api.post(`/api/clients/${encodeURIComponent(clientName)}/qr/${qrId}/deactivate`),
  bulkActivate: (clientName, qrIds) =>
    api.post(`/api/clients/${encodeURIComponent(clientName)}/bulk-activate`, {
      qr_ids: qrIds,
      confirmation: true,
    }),
  bulkDeactivate: (clientName, qrIds) =>
    api.post(`/api/clients/${encodeURIComponent(clientName)}/bulk-deactivate`, {
      qr_ids: qrIds,
      confirmation: true,
    }),
  activateAll: (clientName) =>
    api.post(`/api/clients/${encodeURIComponent(clientName)}/activate-all`),
  deactivateAll: (clientName) =>
    api.post(`/api/clients/${encodeURIComponent(clientName)}/deactivate-all`),
};

// Global Search
export const searchAPI = {
  global: (query) => api.get('/api/search/global', { params: { q: query } }),
};

export default api;
