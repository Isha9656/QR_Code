import { useEffect, useState } from 'react';
import { authAPI } from '../services/api';

function evaluatePasswordRules(password, confirmPassword) {
  return {
    minLength: password.trim().length >= 10,
    hasUpper: /[A-Z]/.test(password),
    hasLower: /[a-z]/.test(password),
    hasNumber: /[0-9]/.test(password),
    hasSpecial: /[^A-Za-z0-9\s]/.test(password),
    matches: password.length > 0 && password === confirmPassword,
  };
}

function getSpecificPasswordError(password, confirmPassword) {
  const rules = evaluatePasswordRules(password, confirmPassword);
  if (!rules.minLength) return 'Password is too short.';
  if (!rules.hasUpper) return 'Uppercase letter is missing.';
  if (!rules.hasLower) return 'Lowercase letter is missing.';
  if (!rules.hasNumber) return 'Number is missing.';
  if (!rules.hasSpecial) return 'Special character is missing.';
  if (!rules.matches) return 'Passwords do not match.';
  return '';
}

export default function AdminRecovery({ onBack, onRecovered }) {
  const [challengeId, setChallengeId] = useState('');
  const [otp, setOtp] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showNewPassword, setShowNewPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [retrySeconds, setRetrySeconds] = useState(0);
  const [error, setError] = useState('');
  const [otpError, setOtpError] = useState('');
  const [passwordError, setPasswordError] = useState('');
  const [statusMessage, setStatusMessage] = useState('');
  const [done, setDone] = useState(false);

  const rules = evaluatePasswordRules(newPassword, confirmPassword);

  useEffect(() => {
    if (retrySeconds <= 0) return;
    const timer = setTimeout(() => setRetrySeconds((s) => Math.max(0, s - 1)), 1000);
    return () => clearTimeout(timer);
  }, [retrySeconds]);

  const handleRequestCode = async () => {
    if (busy || retrySeconds > 0) return;
    setError('');
    setOtpError('');
    setPasswordError('');
    setStatusMessage('');
    setBusy(true);
    try {
      const res = await authAPI.requestAdminRecovery();
      const cid = res.data?.challenge_id;
      if (!cid) {
        throw new Error('Missing challenge');
      }
      setChallengeId(cid);
      setOtp('');
      setNewPassword('');
      setConfirmPassword('');
      setRetrySeconds(60);
      setStatusMessage(
        'Check the registered VAJRA QR Administrator inbox. The 6-digit code expires in 5 minutes.'
      );
    } catch (err) {
      const status = err.response?.status;
      if (status === 429) {
        const retryHeader = Number(err.response?.headers?.['retry-after']) || 60;
        setRetrySeconds(retryHeader);
        setError(`Too many requests. Try again in ${retryHeader} seconds.`);
      } else {
        setError('Password recovery is currently unavailable. Please try again later.');
      }
    } finally {
      setBusy(false);
    }
  };

  const handleNewPasswordChange = (value) => {
    setNewPassword(value);
    if (passwordError) {
      setPasswordError(getSpecificPasswordError(value, confirmPassword));
    }
  };

  const handleConfirmPasswordChange = (value) => {
    setConfirmPassword(value);
    if (passwordError) {
      setPasswordError(getSpecificPasswordError(newPassword, value));
    }
  };

  const handleResetPassword = async (e) => {
    e.preventDefault();
    if (busy) return;
    setError('');
    setOtpError('');
    setPasswordError('');

    let hasClientError = false;
    if (!/^[0-9]{6}$/.test(otp.trim())) {
      setOtpError('Enter the 6-digit verification code.');
      hasClientError = true;
    }

    const specificPwErr = getSpecificPasswordError(newPassword, confirmPassword);
    if (specificPwErr) {
      setPasswordError(specificPwErr);
      hasClientError = true;
    }

    if (hasClientError) {
      return;
    }

    setBusy(true);
    try {
      await authAPI.resetAdminRecovery(challengeId, otp.trim(), newPassword);
      localStorage.removeItem('token');
      localStorage.removeItem('user');
      setOtp('');
      setNewPassword('');
      setConfirmPassword('');
      setDone(true);
      if (onRecovered) {
        onRecovered();
      }
    } catch (err) {
      const status = err.response?.status;
      if (status === 429) {
        const retryHeader = Number(err.response?.headers?.['retry-after']) || 60;
        setError(`Too many requests. Try again in ${retryHeader} seconds.`);
      } else if (status === 400) {
        setOtpError('Invalid or expired OTP.');
      } else if (status === 422) {
        const clientPwErr = getSpecificPasswordError(newPassword, confirmPassword);
        if (clientPwErr) {
          setPasswordError(clientPwErr);
        } else {
          setOtpError('Invalid recovery request. Request a new OTP code if needed.');
        }
      } else {
        setError('Password recovery is currently unavailable. Please try again later.');
      }
    } finally {
      setBusy(false);
    }
  };

  const checklistItems = [
    { key: 'minLength', label: 'At least 10 characters', ok: rules.minLength },
    { key: 'hasUpper', label: 'One uppercase letter', ok: rules.hasUpper },
    { key: 'hasLower', label: 'One lowercase letter', ok: rules.hasLower },
    { key: 'hasNumber', label: 'One number', ok: rules.hasNumber },
    { key: 'hasSpecial', label: 'One special character', ok: rules.hasSpecial },
    { key: 'matches', label: 'Passwords match', ok: rules.matches },
  ];

  return (
    <div>
      {done ? (
        <div style={{ textAlign: 'center' }}>
          <div
            role="status"
            style={{
              background: 'rgba(16, 185, 129, 0.14)',
              border: '1px solid rgba(16, 185, 129, 0.35)',
              color: '#065f46',
              padding: '12px 14px',
              borderRadius: '10px',
              fontSize: '0.88rem',
              marginBottom: '16px',
            }}
          >
            Password updated. All existing QR sessions have been invalidated. Sign in with your new password.
          </div>
          <button type="button" className="btn btn-primary btn-block btn-lg" onClick={onBack}>
            Return to Sign In
          </button>
        </div>
      ) : (
        <>
          <p
            role="status"
            style={{ fontSize: '0.85rem', color: '#475569', marginBottom: '14px', textAlign: 'center' }}
          >
            {statusMessage || 'Send a 6-digit reset code to the registered VAJRA QR Administrator mailbox.'}
          </p>

          {error && <div className="login-error" role="alert">{error}</div>}

          {challengeId && (
            <form onSubmit={handleResetPassword} noValidate style={{ marginBottom: '12px' }}>
              <div className="form-group">
                <label className="form-label" htmlFor="recovery-otp">6-Digit OTP Code</label>
                <input
                  id="recovery-otp"
                  type="text"
                  inputMode="numeric"
                  pattern="[0-9]{6}"
                  maxLength={6}
                  className="form-input"
                  value={otp}
                  onChange={(e) => {
                    const cleaned = e.target.value.replace(/[^0-9]/g, '').slice(0, 6);
                    setOtp(cleaned);
                    if (otpError && /^[0-9]{6}$/.test(cleaned)) {
                      setOtpError('');
                    }
                  }}
                  placeholder="Enter 6-digit code"
                  autoComplete="one-time-code"
                  required
                />
                {otpError && (
                  <div id="recovery-otp-error" className="login-error" role="alert" style={{ marginTop: '6px', marginBottom: 0 }}>
                    {otpError}
                  </div>
                )}
              </div>

              <div className="form-group">
                <label className="form-label" htmlFor="recovery-new-password">New Password</label>
                <div style={{ position: 'relative' }}>
                  <input
                    id="recovery-new-password"
                    type={showNewPassword ? 'text' : 'password'}
                    className="form-input"
                    style={{ paddingRight: '42px' }}
                    value={newPassword}
                    onChange={(e) => handleNewPasswordChange(e.target.value)}
                    placeholder="At least 10 characters"
                    minLength={10}
                    maxLength={256}
                    autoComplete="new-password"
                    required
                  />
                  <button
                    id="toggle-new-password"
                    type="button"
                    aria-label={showNewPassword ? 'Hide new password' : 'Show new password'}
                    onClick={() => setShowNewPassword((v) => !v)}
                    style={{
                      position: 'absolute',
                      right: '10px',
                      top: '50%',
                      transform: 'translateY(-50%)',
                      background: 'none',
                      border: 'none',
                      cursor: 'pointer',
                      color: '#64748b',
                      fontSize: '0.85rem',
                      padding: '4px',
                    }}
                  >
                    {showNewPassword ? '🙈' : '👁️'}
                  </button>
                </div>

                <ul
                  id="password-checklist"
                  aria-label="Password requirements"
                  style={{
                    listStyle: 'none',
                    padding: '8px 10px',
                    margin: '8px 0 0 0',
                    background: '#f8fafc',
                    border: '1px solid #e2e8f0',
                    borderRadius: '8px',
                    fontSize: '0.78rem',
                    display: 'grid',
                    gap: '4px',
                  }}
                >
                  {checklistItems.map((item) => (
                    <li
                      key={item.key}
                      data-rule={item.key}
                      data-satisfied={item.ok ? 'true' : 'false'}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: '6px',
                        color: item.ok ? '#15803d' : '#64748b',
                        fontWeight: item.ok ? 600 : 400,
                      }}
                    >
                      <span aria-hidden="true">{item.ok ? '✓' : '○'}</span>
                      <span>{item.label}</span>
                    </li>
                  ))}
                </ul>
              </div>

              <div className="form-group">
                <label className="form-label" htmlFor="recovery-confirm-password">Confirm New Password</label>
                <div style={{ position: 'relative' }}>
                  <input
                    id="recovery-confirm-password"
                    type={showConfirmPassword ? 'text' : 'password'}
                    className="form-input"
                    style={{ paddingRight: '42px' }}
                    value={confirmPassword}
                    onChange={(e) => handleConfirmPasswordChange(e.target.value)}
                    placeholder="Confirm new password"
                    minLength={10}
                    maxLength={256}
                    autoComplete="new-password"
                    required
                  />
                  <button
                    id="toggle-confirm-password"
                    type="button"
                    aria-label={showConfirmPassword ? 'Hide confirm password' : 'Show confirm password'}
                    onClick={() => setShowConfirmPassword((v) => !v)}
                    style={{
                      position: 'absolute',
                      right: '10px',
                      top: '50%',
                      transform: 'translateY(-50%)',
                      background: 'none',
                      border: 'none',
                      cursor: 'pointer',
                      color: '#64748b',
                      fontSize: '0.85rem',
                      padding: '4px',
                    }}
                  >
                    {showConfirmPassword ? '🙈' : '👁️'}
                  </button>
                </div>
                {passwordError && (
                  <div id="recovery-password-error" className="login-error" role="alert" style={{ marginTop: '6px', marginBottom: 0 }}>
                    {passwordError}
                  </div>
                )}
              </div>

              <button
                id="recovery-submit"
                type="submit"
                className="btn btn-primary btn-block btn-lg"
                disabled={busy}
              >
                {busy ? 'Resetting Password...' : 'Reset Password'}
              </button>
            </form>
          )}

          <button
            id="recovery-send-code"
            type="button"
            className={challengeId ? 'btn btn-secondary btn-block' : 'btn btn-primary btn-block btn-lg'}
            style={{ marginBottom: '10px' }}
            disabled={busy || retrySeconds > 0}
            onClick={handleRequestCode}
          >
            {retrySeconds > 0
              ? `Resend Code in ${retrySeconds}s`
              : challengeId
              ? 'Resend Reset Code'
              : 'Send Reset Code'}
          </button>

          <button
            id="recovery-back-login"
            type="button"
            className="btn btn-outline btn-block"
            disabled={busy}
            onClick={onBack}
          >
            Back to Sign In
          </button>
        </>
      )}
    </div>
  );
}
