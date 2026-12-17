import { useEffect, useState } from 'react';
import { authAPI } from '../services/api';

const PASSWORD_POLICY_MESSAGE =
  'Use a password with at least 10 characters, including an uppercase letter, a lowercase letter, a number and a special character.';

const SPECIAL_CHAR_REGEX = /[!@#$%^&*()\-_=+\[\]{}|;:,.<>?/`~]/;

function isStrongPassword(password) {
  return (
    password.trim().length >= 10 &&
    /[A-Z]/.test(password) &&
    /[a-z]/.test(password) &&
    /[0-9]/.test(password) &&
    SPECIAL_CHAR_REGEX.test(password)
  );
}

export default function AdminRecovery({ onBack, onRecovered }) {
  const [challengeId, setChallengeId] = useState('');
  const [otp, setOtp] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [retrySeconds, setRetrySeconds] = useState(0);
  const [error, setError] = useState('');
  const [otpError, setOtpError] = useState('');
  const [passwordError, setPasswordError] = useState('');
  const [statusMessage, setStatusMessage] = useState('');
  const [done, setDone] = useState(false);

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

    if (!isStrongPassword(newPassword)) {
      setPasswordError(PASSWORD_POLICY_MESSAGE);
      hasClientError = true;
    } else if (newPassword !== confirmPassword) {
      setPasswordError('Passwords do not match.');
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
        setOtpError('Invalid or expired recovery code. Request a new code if attempts are exhausted.');
      } else if (status === 422) {
        setPasswordError(PASSWORD_POLICY_MESSAGE);
      } else {
        setError('Password recovery is currently unavailable. Please try again later.');
      }
    } finally {
      setBusy(false);
    }
  };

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
                    setOtp(e.target.value.replace(/[^0-9]/g, '').slice(0, 6));
                    if (otpError) setOtpError('');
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
                <input
                  id="recovery-new-password"
                  type="password"
                  className="form-input"
                  value={newPassword}
                  onChange={(e) => {
                    setNewPassword(e.target.value);
                    if (passwordError) setPasswordError('');
                  }}
                  placeholder="At least 10 characters"
                  minLength={10}
                  maxLength={256}
                  autoComplete="new-password"
                  required
                />
              </div>
              <div className="form-group">
                <label className="form-label" htmlFor="recovery-confirm-password">Confirm New Password</label>
                <input
                  id="recovery-confirm-password"
                  type="password"
                  className="form-input"
                  value={confirmPassword}
                  onChange={(e) => {
                    setConfirmPassword(e.target.value);
                    if (passwordError) setPasswordError('');
                  }}
                  placeholder="Confirm new password"
                  minLength={10}
                  maxLength={256}
                  autoComplete="new-password"
                  required
                />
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
