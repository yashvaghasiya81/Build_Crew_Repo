# Keycloak realms (spec 016)

One realm per tenant, imported on Keycloak's first start (`--import-realm`). Synthetic users only, password
`changeme` (dev). A realm that already exists is not re-imported: change it in the Keycloak admin console
(`https://<host>/kc/admin/`, user `admin`, password `KEYCLOAK_ADMIN_PASSWORD`) or drop the `keycloak`
database to re-import.

Client `build-crew`: public, Authorization Code + PKCE (S256) only; redirect URI `https://<host>/sso/login.html`.
Add your host to `redirectUris` if it is not `192.168.1.11`, `localhost` or `127.0.0.1`.
