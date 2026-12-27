# Authentication

[Desk](../README.md) / [API directory](README.md) · [Shared rules](shared.md)

### Sign in or link an account?

**Sign in with Google** starts on the login page. Choose this when the browser needs a Samebench login. The first route returns the Google URL. Its callback verifies the result and signs the learner in or creates a new learner.

**Link Google** starts in Settings after password sign-in. For example, Aditya originally used a password and now wants the Google button to open the same workspaces. Linking adds a second way to access that existing account. Each flow has its own start and callback. A normal Google login calls the sign-in start and sign-in callback only.

If the Google email matches a password account with no Google identity, Desk returns `409 LINK_REQUIRED`. Sign in with the password and choose **Link Google**. Never merge accounts from the email alone. Keep the original login session available across the redirect. After a page reload, restore the access token with the refresh cookie before submitting the link callback. Bind link intent and state to that same login.

#### Start Google sign-in

| Field | Contract |
| --- | --- |
| Route | `GET /api/v1/auth/oauth/google` |
| Request headers | None required |
| Request body | None |
| 200 JSON | `{"status":"success","message":"Google sign-in URL created.","data":{"url":"https://accounts.google.com/o/oauth2/v2/auth?state=login-example&client_id=example&response_type=code","expires_in":600}}` |
| Response headers | Set-Cookie for __Host-sb_oauth, lifetime 600 seconds. |
| What Desk does | Start a login attempt. The browser navigates to data.url. The example shortens the URL. |
| Other outcomes | 503 DEPENDENCY_UNAVAILABLE |

#### Finish Google sign-in

| Field | Contract |
| --- | --- |
| Route | `POST /api/v1/auth/oauth/google/callback` |
| Request headers | `Content-Type: application/json` · `Cookie: __Host-sb_oauth={transaction_cookie}` · `Origin: https://app.example.com` |
| Request body | `{"code":"example-code","state":"login-example"}` |
| 200 JSON | `{"status":"success","message":"Authentication complete.","data":{"user_id":"80000000-0000-4000-8000-000000000001","onboarding":false,"access_token":"example-core-token","token_type":"Bearer","expires_in":86400}}` |
| 201 JSON | `{"status":"success","message":"Account created.","data":{"user_id":"80000000-0000-4000-8000-000000000001","onboarding":true,"access_token":"example-core-token","token_type":"Bearer","expires_in":86400}}` |
| Response headers | Set-Cookie for __Host-sb_refresh. See browser login below. Expire the transaction cookie. |
| What Desk does | Verify the login transaction and exchange the code. A known Google subject starts a login. A new subject with an unused verified email creates an account and a trial. |
| Other outcomes | 400 INVALID_OAUTH_STATE, 401 INVALID_GOOGLE_PROOF, 409 LINK_REQUIRED |

#### Register with a password

| Field | Contract |
| --- | --- |
| Route | `POST /api/v1/auth/credential/signup` |
| Request headers | `Content-Type: application/json` · `Origin: https://app.example.com` |
| Request body | `{"email":"learner@example.com","password":"a-long-example-passphrase"}` |
| 201 JSON | `{"status":"success","message":"Account created.","data":{"user_id":"80000000-0000-4000-8000-000000000001","onboarding":true,"access_token":"example-core-token","token_type":"Bearer","expires_in":86400}}` |
| Response headers | Set-Cookie for __Host-sb_refresh. See browser login below. |
| What Desk does | Create the learner, profile, entitlement and login once. New learners need onboarding. |
| Other outcomes | 409 ACCOUNT_EXISTS, 422 VALIDATION_FAILED |

#### Sign in with a password

| Field | Contract |
| --- | --- |
| Route | `POST /api/v1/auth/credential/signin` |
| Request headers | `Content-Type: application/json` · `Origin: https://app.example.com` |
| Request body | `{"email":"learner@example.com","password":"a-long-example-passphrase"}` |
| 200 JSON | `{"status":"success","message":"Authentication complete.","data":{"user_id":"80000000-0000-4000-8000-000000000001","onboarding":false,"access_token":"example-core-token","token_type":"Bearer","expires_in":86400}}` |
| 401 JSON | `{"status":"error","message":"Authentication failed.","data":{"code":"INVALID_CREDENTIALS"}}` |
| Response headers | Set-Cookie for __Host-sb_refresh. See browser login below. |
| What Desk does | Check an existing account. The onboarding flag depends on saved completion, including for returning learners. |
| Other outcomes | 401 INVALID_CREDENTIALS |

#### Renew a login

| Field | Contract |
| --- | --- |
| Route | `POST /api/v1/auth/refresh` |
| Request headers | `Cookie: __Host-sb_refresh={refresh_cookie}` · `Origin: https://app.example.com` |
| Request body | None |
| 200 JSON | `{"status":"success","message":"Login renewed.","data":{"user_id":"80000000-0000-4000-8000-000000000001","onboarding":false,"access_token":"example-core-token","token_type":"Bearer","expires_in":86400}}` |
| Response headers | Set-Cookie for __Host-sb_refresh. See browser login below. |
| What Desk does | Rotate the refresh secret. The cookie is sent by the browser. Read the new access token from data. |
| Other outcomes | 401 INVALID_REFRESH |

#### Sign out

| Field | Contract |
| --- | --- |
| Route | `POST /api/v1/auth/logout` |
| Request headers | `Cookie: __Host-sb_refresh={refresh_cookie}` · `Origin: https://app.example.com` |
| Request body | None |
| 200 JSON | `{"status":"success","message":"Signed out.","data":null}` |
| Response headers | Expire __Host-sb_refresh with Max-Age=0. |
| What Desk does | Revoke the current login. A missing or already expired cookie is a successful no-op. |
| Other outcomes | 403 INVALID_ORIGIN |

#### Start linking Google in Settings

| Field | Contract |
| --- | --- |
| Route | `POST /api/v1/auth/oauth/google/link` |
| Request headers | `Authorization: Bearer {access_token}` · `Content-Type: application/json` · `Origin: https://app.example.com` |
| Request body | `{"password":"a-long-example-passphrase"}` |
| 200 JSON | `{"status":"success","message":"Google linking URL created.","data":{"url":"https://accounts.google.com/o/oauth2/v2/auth?state=link-example&client_id=example&response_type=code","expires_in":600}}` |
| Response headers | Set-Cookie for __Host-sb_oauth, lifetime 600 seconds. |
| What Desk does | The password user is already signed in. Verify the current password, then bind a fresh Google transaction to that user, login and link purpose. |
| Other outcomes | 401 INVALID_CREDENTIALS, 409 ALREADY_LINKED |

#### Finish linking Google in Settings

| Field | Contract |
| --- | --- |
| Route | `POST /api/v1/auth/oauth/google/link/callback` |
| Request headers | `Authorization: Bearer {access_token}` · `Content-Type: application/json` · `Cookie: __Host-sb_oauth={transaction_cookie}` · `Origin: https://app.example.com` |
| Request body | `{"code":"link-code","state":"link-example"}` |
| 200 JSON | `{"status":"success","message":"Google account linked.","data":null}` |
| Response headers | Expire __Host-sb_oauth. Keep the current login. |
| What Desk does | Attach the verified Google subject to the existing learner after checking the same login and verified matching email. Keep the current account, workspaces and trial. |
| Other outcomes | 400 INVALID_OAUTH_STATE, 403 LINK_MISMATCH, 409 IDENTITY_IN_USE |

**Credential request**

```json
{
  "email": "learner@example.com",
  "password": "a-long-example-passphrase"
}
```

**Login response**

```json
{
  "status": "success",
  "message": "Authentication complete.",
  "data": {
    "user_id": "80000000-0000-4000-8000-000000000001",
    "onboarding": true,
    "access_token": "example-core-token",
    "token_type": "Bearer",
    "expires_in": 86400
  }
}
```

**Sign-up** trims and case-folds email according to the unique index, validates the password, hashes it with a password hashing library and atomically creates the account, profile, entitlement and login. A duplicate returns 409 `ACCOUNT_EXISTS`. Apply rate limits. The specific conflict exposes whether an account exists, which is a tradeoff to review before public signup.

**Sign-in** verifies an existing password hash. Unknown email, wrong password and a Google-only account all return 401 `INVALID_CREDENTIALS` with “Authentication failed.” A valid login never recreates the trial. A restricted account cannot start a login.

**Browser login** uses a one-day access token held in memory. Keep the refresh secret in a Secure, HttpOnly, SameSite=Lax host-only cookie. Store its hash and expiry in `auth_sessions`. Rotate it atomically on refresh and serialize concurrent refreshes in Next.js. Validate the browser Origin for cookie-based writes, restrict credentialed CORS to the app origin and reject revoked login sessions. Logout is idempotent.

### Google flow

1. Desk generates random state, a nonce and a PKCE S256 challenge. Bind them to a short-lived browser transaction, its purpose and the configured Next.js redirect URI. Send the complete authorization URL in `data.url`. Transaction lifetime is 10 minutes.

2. Google redirects the browser to the registered **Next.js GET page**. That page handles cancellation or posts `{"code":"example-code","state":"login-example"}` to Desk with cookies. Clear callback parameters from the address bar. Google does not POST JSON to Go.

3. Desk checks the state and transaction, consumes the attempt, exchanges the code with its verifier and validates the Google ID token signature, issuer, audience, expiry and nonce. Reject invalid state with 400 `INVALID_OAUTH_STATE` and invalid proof with 401. Google credentials stay server-side.

4. Resolve `auth_identities(provider, provider_subject)` using Google’s verified `sub`. On a new subject require verified email. If no account exists, create the account, Google identity, profile, trial and login together. Handle concurrent unique conflicts by rechecking the identity.

5. If only the email matches, return 409 `LINK_REQUIRED`. Require password sign-in and explicit linking with a fresh link transaction. Recheck the same signed-in account, verified email and subject uniqueness before committing. Reject a subject linked elsewhere. Never overwrite an existing password or transfer an identity.

See [Google OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect) and [OAuth security guidance](https://www.rfc-editor.org/rfc/rfc9700.html).

Next · [Onboarding and profile](profile.md)
