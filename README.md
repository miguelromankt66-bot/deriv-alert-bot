# Astrotrading — Deriv Alert Bot (Modelo v3)

Bot de alertas **solo lectura** (no ejecuta operaciones) para índices sintéticos de **Deriv** (`V10`, `V25`, `V50`, `V75`, `V100`, etc.) en **`M15`, `M30` y `H1`** (con `H4` automático como filtro de tendencia mayor).

Envía alertas **Grado A+** con gráfico oscuro + caja SL/TP estilo TradingView directo a **Telegram**.

---

## Ejecutar 24/7 GRATIS con GitHub Actions (sin PC encendida)

1. Crea una cuenta gratis en [github.com](https://github.com) (si no tienes una).
2. Crea un nuevo repositorio llamado `deriv-alert-bot`:
   * **Público:** minutos de GitHub Actions **100% gratis e ilimitados** cada 15 min *(tus claves nunca se suben al código, van cifradas en Secrets)*.
   * **Privado:** incluye 2,000 min gratis/mes → cambia `*/15` por `*/30` en `.github/workflows/deriv_scanner.yml`.
3. Sube los archivos del proyecto (el archivo `.env` está en `.gitignore` y nunca se sube).
4. En tu repositorio de GitHub ve a **Settings → Secrets and variables → Actions → New repository secret** y crea 2 secretos:
   * `TELEGRAM_BOT_TOKEN`: tu token de `@BotFather`
   * `TELEGRAM_CHAT_ID`: tu ID numérico de `@userinfobot`
5. Ve a la pestaña **Actions → Astrotrading Deriv Alert Scanner → Run workflow**, marca `test_telegram` la primera vez y pulsa **Run workflow** para confirmar que llega a tu celular.

---

## Ejecutar en tu PC (Windows)

* Doble clic en `iniciar_bot.bat`, o desde PowerShell:
  ```powershell
  .\.venv\Scripts\python.exe run_scanner.py --once          # 1 escaneo en vivo
  .\.venv\Scripts\python.exe run_scanner.py                 # Escaneo continuo
  .\.venv\Scripts\python.exe run_scanner.py --audit         # Auditoría histórica en Deriv
  .\.venv\Scripts\python.exe run_scanner.py --test-telegram # Prueba de Telegram
  ```
