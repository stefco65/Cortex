# Cortex na serwerze zdalnym

Lokalnie klienci uruchamiają `cortex mcp` przez stdio i nic nie trzeba wdrażać. Ten dokument opisuje wariant zdalny: jeden serwer z pamięcią, do którego łączą się klienci z różnych komputerów przez **Streamable HTTP** z tokenami integracji.

## 1. Integracje i tokeny

Każdy klient dostaje własną integrację: nazwę, tryb zapisu, zakresy i token.

| Tryb | Co może agent |
|---|---|
| `read` | tylko odczyt |
| `propose` (domyślny) | odczyt + propozycje do akceptacji w `cortex review` |
| `write` | jak `propose`, ale bezpieczne propozycje są akceptowane od razu: nowe fakty o istniejących encjach, rodzaju z listy `--auto-kind` (domyślnie `experience`, `state`, `attribute`, `note`), pochodzenia innego niż wniosek modelu, bez podejrzenia duplikatu ani sprzeczności; nowe relacje. Zmiany istniejących faktów, zasady, preferencje i decyzje zawsze czekają na człowieka. |

```bash
cortex integration add laptop-claude --mode propose -s global -s work -s 'project:*'
cortex integration add telefon --mode read -s global
cortex integration list
cortex integration edit laptop-claude --mode write --auto-kind experience --auto-kind state
cortex integration rotate telefon      # nowy token, stary przestaje działać od razu
cortex integration revoke telefon
```

Token (`ctx_…`) jest pokazywany tylko raz; w bazie zostaje jego skrót SHA-256. Integracji można też użyć lokalnie: `cortex mcp --integration laptop-claude` (tryb i zakresy z integracji, bez tokenu).

## 2. Uruchomienie bez Dockera

```bash
cortex mcp --transport http --host 127.0.0.1 --port 8765 \
  --public-url https://cortex.example.com --allowed-host cortex.example.com
```

Serwer odmawia startu, jeśli nie ma żadnej aktywnej integracji. Każde żądanie bez ważnego tokenu dostaje `401`. `--allowed-host` włącza ochronę przed DNS rebinding dla podanej domeny.

## 3. Docker + Caddy (TLS)

```bash
echo "CORTEX_DOMAIN=cortex.example.com" > .env     # domena wskazująca na serwer
docker compose up -d --build
docker compose exec cortex cortex init
docker compose exec cortex cortex integration add laptop --mode propose
```

`compose.yaml` uruchamia Cortex (wolumen `cortex-data` z bazą) i Caddy, który sam pobiera certyfikat Let's Encrypt i przekazuje ruch do `cortex:8765` bez buforowania (SSE). Port 8765 nie jest wystawiony na zewnątrz.

Akceptacja propozycji na serwerze: `docker compose exec -it cortex cortex review`.

## 4. Podłączenie klientów przez HTTP

Adres: `https://cortex.example.com/mcp`, nagłówek `Authorization: Bearer ctx_…`.

- **Claude Code:** `claude mcp add --scope user --transport http cortex https://cortex.example.com/mcp --header "Authorization: Bearer ctx_…"`
- **Codex CLI** (`~/.codex/config.toml`):
  ```toml
  [mcp_servers.cortex]
  url = "https://cortex.example.com/mcp"
  bearer_token_env_var = "CORTEX_TOKEN"   # export CORTEX_TOKEN=ctx_… w powłoce
  ```
- **Gemini CLI** (`~/.gemini/settings.json`):
  ```json
  { "mcpServers": { "cortex": {
      "httpUrl": "https://cortex.example.com/mcp",
      "headers": { "Authorization": "Bearer ctx_…" } } } }
  ```
- **Claude Desktop:** plik konfiguracyjny obsługuje tylko serwery stdio, więc zdalny Cortex podłącza się przez most, np. `npx mcp-remote https://cortex.example.com/mcp --header "Authorization: Bearer ctx_…"` jako `command`/`args` (nie testowane), albo lokalny `cortex mcp` na kopii bazy.

## 5. Panel na serwerze

Najprościej i najbezpieczniej przez tunel SSH, bez wystawiania panelu do sieci:

```bash
ssh -L 8770:127.0.0.1:8770 serwer
# na serwerze:
CORTEX_UI_KEY=$(openssl rand -base64 24) cortex ui     # albo: docker compose exec cortex cortex ui
```

Potem na laptopie otwórz link wypisany przez `cortex ui` (`http://localhost:8770/login?key=…`).

Panel za Caddy (publiczna domena) wymaga jawnej zgody: `cortex ui --host 0.0.0.0 --allow-remote --allowed-host panel.example.com`, stałego klucza w `CORTEX_UI_KEY` i TLS. Ciasteczko sesji jest wtedy oznaczone `Secure`. Token integracji daje w panelu tylko odczyt w zakresach tej integracji.

## 5a. Audyt

Każde wywołanie narzędzia MCP trafia do dziennika: kiedy, która integracja, kanał (`mcp-stdio`/`mcp-http`), operacja, identyfikatory obiektów i wynik. Bez treści faktów.

```bash
cortex audit                         # ostatnie operacje
cortex audit --actor agent:laptop    # jedna integracja
cortex audit --object fct_…          # kto czytał lub zmieniał dany fakt
```

## 6. Kopie zapasowe

```bash
cortex backup /kopie/cortex-$(date +%F).db             # spójna kopia także przy działającym serwerze
docker compose exec cortex cortex backup /data/kopie/cortex-$(date +%F).db
cortex export /kopie/cortex-$(date +%F).jsonl         # format niezależny od SQLite
```

Eksport JSONL nie zawiera integracji ani dziennika audytu (tokeny i ślady dostępu zostają w bazie).
