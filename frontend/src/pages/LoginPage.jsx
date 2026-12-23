import { useState } from 'react';
import { useAuth } from '../context/AuthContext';
import AdminRecovery from '../components/AdminRecovery';

export default function LoginPage() {
  const { login } = useAuth();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(false);
  const [showRecovery, setShowRecovery] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setNotice('');
    setLoading(true);
    try {
      await login(username, password);
    } catch (err) {
      setError(err.response?.data?.detail || 'Login failed. Please try again.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="login-page">
      <div className="login-card">
        <div className="login-logo">
          <div className="logo-icon">
            <img src={`${import.meta.env.BASE_URL}vajra-icon.png?v=2`} alt="VAJRA" style={{ width: 44, height: 44, objectFit: 'contain', display: 'block', margin: '0 auto' }} />
          </div>
          <h2>VAJRA QR Management</h2>
          <p>{showRecovery ? 'Administrator Password Recovery' : 'Internal Management System'}</p>
        </div>

        {showRecovery ? (
          <AdminRecovery
            onBack={() => {
              setShowRecovery(false);
              setPassword('');
              setError('');
            }}
            onRecovered={() => {
              setPassword('');
              setNotice('Password updated. Please sign in with your new password.');
            }}
          />
        ) : (
          <>
            {notice && (
              <div
                role="status"
                style={{
                  background: 'rgba(16, 185, 129, 0.14)',
                  border: '1px solid rgba(16, 185, 129, 0.35)',
                  color: '#065f46',
                  padding: '10px 12px',
                  borderRadius: '8px',
                  fontSize: '0.84rem',
                  marginBottom: '14px',
                }}
              >
                {notice}
              </div>
            )}
            {error && <div className="login-error">{error}</div>}

            <form onSubmit={handleSubmit}>
              <div className="form-group">
                <label className="form-label" htmlFor="login-username">Email or Username</label>
                <input
                  id="login-username"
                  type="text"
                  className="form-input"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="Enter admin email or username"
                  required
                  autoComplete="username"
                />
              </div>
              <div className="form-group">
                <label className="form-label" htmlFor="login-password">Password</label>
                <input
                  id="login-password"
                  type="password"
                  className="form-input"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter password"
                  required
                  autoComplete="current-password"
                />
              </div>
              <button
                id="login-submit"
                type="submit"
                className="btn btn-primary btn-block btn-lg"
                disabled={loading}
              >
                {loading ? 'Signing in...' : 'Sign In'}
              </button>
            </form>

            <div style={{ textAlign: 'center', marginTop: '14px' }}>
              <button
                id="forgot-password-link"
                type="button"
                onClick={() => {
                  setError('');
                  setNotice('');
                  setShowRecovery(true);
                }}
                style={{
                  background: 'none',
                  border: 'none',
                  color: '#2563eb',
                  cursor: 'pointer',
                  fontSize: '0.85rem',
                  fontWeight: 500,
                  textDecoration: 'underline',
                }}
              >
                Forgot password?
              </button>
            </div>

            <p style={{ textAlign: 'center', marginTop: '14px', fontSize: '0.78rem', color: '#94a3b8' }}>
              Contact admin for account access
            </p>
          </>
        )}
      </div>
    </div>
  );
}
