# Google Sign-In production deployment

Real-Connect uses Google Identity Services (GIS) in **popup** mode. The browser receives a Google ID token and posts it to Django at `POST /api/v1/auth/google/`. Django verifies the token audience against `GOOGLE_CLIENT_ID`.

The public client ID is exposed by `GET /api/v1/auth/google/config/`; it is an OAuth client identifier, **not** a client secret. This lets the Netlify frontend obtain the same client ID used by Django without maintaining a second copy in its build environment.

## Cloud Run environment

Set these non-secret values on the backend service:

| Variable | Value |
| --- | --- |
| `DJANGO_SETTINGS_MODULE` | `config.settings.production` |
| `GOOGLE_CLIENT_ID` | The exact OAuth 2.0 **Web application** client ID from Google Cloud Console |
| `FRONTEND_URL` | `https://real-connection.netlify.app` |
| `API_BASE_URL` | `https://realconnect-5s33hcssva-ew.a.run.app` |
| `ALLOWED_HOSTS` | `realconnect-5s33hcssva-ew.a.run.app` |
| `CORS_ALLOWED_ORIGINS` | `https://real-connection.netlify.app` |
| `CSRF_TRUSTED_ORIGINS` | `https://real-connection.netlify.app,https://realconnect-5s33hcssva-ew.a.run.app` |

Keep the existing production values for `SECRET_KEY`, `DATABASE_URL`, and `REDIS_URL`. Do not replace them with development or localhost values.

## Netlify environment

Set:

| Variable | Value |
| --- | --- |
| `NEXT_PUBLIC_API_URL` | `https://realconnect-5s33hcssva-ew.a.run.app` |

`NEXT_PUBLIC_GOOGLE_CLIENT_ID` is now optional. If it is set, it must exactly match Cloud Run's `GOOGLE_CLIENT_ID`. Otherwise, the frontend reads the public ID from the backend config endpoint.

**Do not** append the frontend URL to the backend URL. These are separate origins. The API client adds `/api/v1` itself.

## Google Cloud Console OAuth client

Open the OAuth 2.0 Client ID of type **Web application** and add this under **Authorized JavaScript origins**:

`https://real-connection.netlify.app`

Add any other real production frontend origin only if the site is actually served there. The current GIS integration uses popup mode, so it does not require a combined backend/frontend redirect URI. Do not enter a value such as:

`https://realconnect-5s33hcssva-ew.a.run.app/https://real-connection.netlify.app/`

That is not a valid origin or redirect URI.

## Verify after deployment

1. Open `https://realconnect-5s33hcssva-ew.a.run.app/api/v1/auth/google/config/`. It should return `enabled: true` and the public client ID.
2. Open `https://realconnect-5s33hcssva-ew.a.run.app/api/v1/health/health/`. It should return HTTP 200.
3. Open `https://real-connection.netlify.app/sign-in`. The Google button should render.
4. Complete a Google sign-in and confirm the app can call `GET /api/v1/auth/me/` after login.

If step 1 reports `enabled: false`, Cloud Run is missing `GOOGLE_CLIENT_ID` or the new revision has not been deployed. If the button renders but Google rejects the origin, correct the OAuth client's Authorized JavaScript origins in Google Cloud Console.
