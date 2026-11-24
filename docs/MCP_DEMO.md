# LoopCasts MCP Server – Demo Guide

## What is MCP?

MCP (Model Context Protocol) is an open standard that lets an AI assistant such as Claude
call functions on an external service to answer questions from real data.  Instead of
pasting spreadsheets into the chat, you connect the AI to this server and it calls the
right function automatically.  The server exposes nine read-only tools over the Django ORM;
each tool accepts typed arguments, queries the database, and returns JSON.  The AI sees the
function names and descriptions and decides which tool to call and with what arguments.

## How to connect

### Option 1 – Local (stdio, Claude Desktop on Windows)

The stdio transport communicates over standard input/output, so Claude Desktop launches the
server as a subprocess.  No network port is opened; the server only runs while Claude is
connected.

1. Install the project dependencies (including `mcp[cli]`) in the virtual environment:
   ```
   pip install "mcp[cli]"
   ```

2. Add the following block to `%APPDATA%\Claude\claude_desktop_config.json`:
   ```json
   {
     "mcpServers": {
       "loopcasts": {
         "command": "C:\\path\\to\\LoopCasts\\.venv\\Scripts\\python.exe",
         "args": ["C:\\path\\to\\LoopCasts\\mcp_server\\server.py"],
         "env": {
           "DJANGO_SETTINGS_MODULE": "config.settings"
         }
       }
     }
   }
   ```
   Replace `C:\\path\\to\\LoopCasts` with the actual path on your machine.

3. Restart Claude Desktop.  You will see a hammer icon (🔨) in the input area; click it
   to browse the available tools.

### Option 2 – Remote (Streamable HTTP, deployed demo)

The HTTP transport starts a web server.  Clients connect over HTTPS and authenticate with
a bearer token.

1. Set environment variables on the server (Render dashboard or `.env`):
   ```
   MCP_API_KEY=<a long random secret>
   MCP_PUBLIC_HOST=loopcasts.onrender.com   # your actual hostname
   ```

2. Start the server alongside the main app.  Add a second Render service (type: Web) or
   run it on a separate port in a startup command:
   ```
   uvicorn mcp_server.asgi:app --host 0.0.0.0 --port 8001
   ```

3. In Claude Desktop, add an HTTP MCP server entry:
   ```json
   {
     "mcpServers": {
       "loopcasts-remote": {
         "url": "https://loopcasts-mcp.onrender.com/mcp",
         "headers": {
           "Authorization": "Bearer <MCP_API_KEY>"
         }
       }
     }
   }
   ```

> **Security note**: The bearer token protects the HTTP endpoint against unauthenticated
> access.  Treat `MCP_API_KEY` as a password: rotate it if it is ever exposed, store it
> only in environment variables, and never commit it to the repository.

---

## Demo questions

Each question shows which tools are expected to be called.  Try these after connecting
Claude Desktop to the server.

### 1. Overdue invoices
> "Which invoices are more than 45 days overdue and what is the total?"

**Expected tools**: `overdue_invoices(min_days_overdue=45)`

---

### 2. Expiring accounts
> "Which accounts expire in the next two weeks?  Are any already past their end date?"

**Expected tools**: `expiring_accounts(within_days=14)`

---

### 3. VAT calculation
> "What is the VAT on a 599 euro team licence for a German company with a VAT number?"

**Expected tools**: `vat_calculator(country="DE", is_company=True, has_vat_number=True, amount_excl="599.00")`

---

### 4. Unmatched payments
> "How many payments are still unmatched and why?"

**Expected tools**: `unmatched_payments_summary()`

---

### 5. Data quality
> "Which data problems should we fix first?"

**Expected tools**: `data_quality_report()`, possibly also `import_issues_summary()`

---

### 6. Course search
> "Which beginner courses are live?"

**Expected tools**: `search_courses(query="", level="beginner")` or
`search_courses(query="beginner")` depending on how the AI interprets the question.

---

### Additional questions to explore

- "Show me the status of invoice 2026-0042."  → `invoice_status`
- "How much revenue did we make in January 2026?"  → `orders_summary`
- "What are the most common import errors?"  → `import_issues_summary`
- "What VAT rules apply to a French private person?"  → `vat_calculator`
- "Are there any public Vimeo videos that should be private?"  → `data_quality_report`

---

## Available tools summary

| Tool | Description |
|---|---|
| `overdue_invoices` | Open invoices older than N days with totals |
| `invoice_status` | Status and payment info for one invoice number |
| `expiring_accounts` | Accounts ending soon + count already overdue |
| `orders_summary` | Revenue per product/country for a date range |
| `unmatched_payments_summary` | Unmatched payment counts and reasons |
| `import_issues_summary` | Unresolved import problems by severity/type |
| `search_courses` | Course catalogue search by title and level |
| `vat_calculator` | VAT amount using the Belgian seller rules |
| `data_quality_report` | Invoice gaps, public videos, unsubscribed contacts |

## Available resources

| URI | Content |
|---|---|
| `loopcasts://vat-rules` | VAT rules table (rates, reverse charge, EU countries) |
| `loopcasts://glossary` | Key terms and abbreviations used in the project |
