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
};

// QR Codes
export const qrAPI = {
  bulkGenerate: (quantity) => api.post('/api/qr/bulk-generate', { quantity }),
  list: (params) => api.get('/api/qr', { params }),
  get: (id) => api.get(`/api/qr/${id}`),
  getHistory: (id) => api.get(`/api/qr/${id}/history`),
  assign: (id, data) => api.post(`/api/qr/${id}/assign`, data),
  reassign: (id, data) => api.post(`/api/qr/${id}/reassign`, data),
  deactivate: (id) => api.post(`/api/qr/${id}/deactivate`),
  reactivate: (id) => api.post(`/api/qr/${id}/reactivate`),
  retire: (id) => api.post(`/api/qr/${id}/retire`),
  recover: (id) => api.post(`/api/qr/${id}/recover`),
  resolve: (token) => api.get(`/api/qr/resolve/${token}`),
  getStats: () => api.get('/api/qr/stats'),
  getBusinesses: () => api.get('/api/qr/businesses'),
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
  overview: () => api.get('/api/analytics/overview'),
  scans: (params) => api.get('/api/analytics/scans', { params }),
};

// Admin, Backups & Audit
export const adminAPI = {
  createBackup: () => api.post('/api/admin/backups'),
  getBackups: () => api.get('/api/admin/backups'),
  downloadBackup: (filename) =>
    api.get(`/api/admin/backups/${filename}/download`, { responseType: 'blob' }),
  getAuditLogs: (params) => api.get('/api/admin/audit-logs', { params }),
};

export default api;
